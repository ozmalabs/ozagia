use std::{
    env, fs,
    fs::OpenOptions,
    io::{self, Write},
    path::{Path, PathBuf},
    process::ExitCode,
    sync::atomic::{AtomicU64, Ordering},
};

use ozagia_report::{
    build_view, builtin_apertures, read_graph, render_html, render_json, repo_apertures,
    ViewOptions,
};
use serde_json::{json, Value};

const MAX_GRAPH_BYTES: i64 = 64 * 1024 * 1024;
const DEFAULT_PYTHON_INT_MAX_STR_DIGITS: usize = 4300;
// Unicode 15.0 decimal digit blocks, matching Python's str/int decimal set.
const DECIMAL_DIGIT_STARTS: [u32; 68] = [
    0x30, 0x660, 0x6F0, 0x7C0, 0x966, 0x9E6, 0xA66, 0xAE6, 0xB66, 0xBE6, 0xC66, 0xCE6, 0xD66,
    0xDE6, 0xE50, 0xED0, 0xF20, 0x1040, 0x1090, 0x17E0, 0x1810, 0x1946, 0x19D0, 0x1A80, 0x1A90,
    0x1B50, 0x1BB0, 0x1C40, 0x1C50, 0xA620, 0xA8D0, 0xA900, 0xA9D0, 0xA9F0, 0xAA50, 0xABF0, 0xFF10,
    0x104A0, 0x10D30, 0x11066, 0x110F0, 0x11136, 0x111D0, 0x112F0, 0x11450, 0x114D0, 0x11650,
    0x116C0, 0x11730, 0x118E0, 0x11950, 0x11C50, 0x11D50, 0x11DA0, 0x11F50, 0x16A60, 0x16AC0,
    0x16B50, 0x1D7CE, 0x1D7D8, 0x1D7E2, 0x1D7EC, 0x1D7F6, 0x1E140, 0x1E2F0, 0x1E4F0, 0x1E950,
    0x1FBF0,
];
static TEMP_FILE_SEQUENCE: AtomicU64 = AtomicU64::new(0);
const USAGE: &str = "usage: ozagia-view [-h] [--aperture APERTURE] [--format {json,html}]\n                   [--root ROOT] [--graph GRAPH] [--out OUT] [--depth DEPTH]\n                   [--node NODE] [--list-apertures]\n";
const HELP: &str = "usage: ozagia-view [-h] [--aperture APERTURE] [--format {json,html}]\n                   [--root ROOT] [--graph GRAPH] [--out OUT] [--depth DEPTH]\n                   [--node NODE] [--list-apertures]\n\nrender a graph snapshot through a data-defined aperture\n\noptions:\n  -h, --help            show this help message and exit\n  --aperture APERTURE   aperture id (default: architecture)\n  --format {json,html}  output format (default: json)\n  --root ROOT           repository root (default: the current git root)\n  --graph GRAPH         graph JSON (default: <root>/.ozagia/graph.json)\n  --out OUT             write to this file instead of stdout\n  --depth DEPTH         scope depth from --node or the aperture's root\n  --node NODE           scope root node id (overrides the aperture)\n  --list-apertures      list available apertures and exit\n";

#[derive(Default)]
struct Args {
    aperture: Option<String>,
    format: Option<String>,
    root: Option<PathBuf>,
    graph: Option<PathBuf>,
    out: Option<PathBuf>,
    depth: Option<ParsedDepth>,
    node: Option<String>,
    list: bool,
    help: bool,
}

#[derive(Clone, Copy)]
struct ParsedDepth {
    value: usize,
    negative: bool,
}

#[derive(Debug)]
enum DepthParseError {
    Invalid,
    TooManyDigits,
}

fn parse_args() -> Result<Args, String> {
    let mut result = Args::default();
    let mut args = env::args().skip(1);
    while let Some(raw_arg) = args.next() {
        let (spelling, inline_value) = raw_arg
            .split_once('=')
            .map(|(option, value)| (option.to_owned(), Some(value.to_owned())))
            .unwrap_or_else(|| (raw_arg.clone(), None));
        let option = canonical_option(&spelling)?;
        match option {
            "--list-apertures" => {
                if let Some(value) = inline_value {
                    return Err(usage_error(format!(
                        "argument {spelling}: ignored explicit argument {}",
                        python_repr(&value)
                    )));
                }
                result.list = true;
            }
            "--aperture" => {
                result.aperture = Some(option_value(&mut args, inline_value, &spelling)?)
            }
            "--format" => {
                let format = option_value(&mut args, inline_value, &spelling)?;
                if format != "json" && format != "html" {
                    return Err(usage_error(format!(
                        "argument {spelling}: invalid choice: {} (choose from 'json', 'html')",
                        python_repr(&format)
                    )));
                }
                result.format = Some(format);
            }
            "--root" => {
                result.root = Some(option_value(&mut args, inline_value, &spelling)?.into())
            }
            "--graph" => {
                result.graph = Some(option_value(&mut args, inline_value, &spelling)?.into())
            }
            "--out" => result.out = Some(option_value(&mut args, inline_value, &spelling)?.into()),
            "--node" => result.node = Some(option_value(&mut args, inline_value, &spelling)?),
            "--depth" => {
                let depth = option_value(&mut args, inline_value, &spelling)?;
                result.depth = Some(parse_python_depth(&depth).map_err(|_error| {
                    usage_error(format!(
                        "argument {spelling}: invalid int value: {}",
                        python_repr(&depth)
                    ))
                })?);
            }
            "-h" | "--help" => {
                if let Some(value) = inline_value {
                    return Err(usage_error(format!(
                        "argument {spelling}: ignored explicit argument {}",
                        python_repr(&value)
                    )));
                }
                result.help = true;
                break;
            }
            _ => unreachable!("canonical_option only returns known options"),
        }
    }
    Ok(result)
}

fn parse_python_depth(value: &str) -> Result<ParsedDepth, DepthParseError> {
    parse_python_depth_with_limit(value, python_int_max_str_digits())
}

fn python_int_max_str_digits() -> Option<usize> {
    match env::var("PYTHONINTMAXSTRDIGITS") {
        Ok(value) => match value.parse::<usize>() {
            Ok(0) => None,
            Ok(limit) if (640..=i32::MAX as usize).contains(&limit) => Some(limit),
            Ok(_) => Some(DEFAULT_PYTHON_INT_MAX_STR_DIGITS),
            Err(_) => Some(DEFAULT_PYTHON_INT_MAX_STR_DIGITS),
        },
        Err(_) => Some(DEFAULT_PYTHON_INT_MAX_STR_DIGITS),
    }
}

fn parse_python_depth_with_limit(
    value: &str,
    digit_limit: Option<usize>,
) -> Result<ParsedDepth, DepthParseError> {
    let value = value.trim_matches(char::is_whitespace);
    let (negative, digits) = if let Some(digits) = value.strip_prefix('+') {
        (false, digits)
    } else if let Some(digits) = value.strip_prefix('-') {
        (true, digits)
    } else {
        (false, value)
    };
    let mut parsed = 0usize;
    let mut digit_count = 0usize;
    let mut previous_was_digit = false;
    let mut nonzero = false;
    for character in digits.chars() {
        match python_decimal_digit(character) {
            Some(digit) => {
                digit_count += 1;
                if digit_limit.is_some_and(|limit| digit_count > limit) {
                    return Err(DepthParseError::TooManyDigits);
                }
                nonzero |= digit != 0;
                parsed = parsed.saturating_mul(10).saturating_add(digit);
                previous_was_digit = true;
            }
            None if character == '_' && previous_was_digit => previous_was_digit = false,
            None => return Err(DepthParseError::Invalid),
        }
    }
    if digit_count == 0 || !previous_was_digit {
        return Err(DepthParseError::Invalid);
    }
    Ok(ParsedDepth {
        value: if negative && nonzero { 0 } else { parsed },
        negative: negative && nonzero,
    })
}

fn python_decimal_digit(character: char) -> Option<usize> {
    let codepoint = character as u32;
    let index = DECIMAL_DIGIT_STARTS.partition_point(|start| *start <= codepoint);
    let start = *DECIMAL_DIGIT_STARTS.get(index.checked_sub(1)?)?;
    (codepoint < start + 10).then_some((codepoint - start) as usize)
}

fn canonical_option(spelling: &str) -> Result<&'static str, String> {
    const OPTIONS: &[&str] = &[
        "--aperture",
        "--format",
        "--graph",
        "--help",
        "--list-apertures",
        "--node",
        "--out",
        "--root",
        "--depth",
    ];
    if spelling == "-h" {
        return Ok("-h");
    }
    if OPTIONS.contains(&spelling) {
        return Ok(OPTIONS
            .iter()
            .copied()
            .find(|option| *option == spelling)
            .unwrap());
    }
    let matches = OPTIONS
        .iter()
        .copied()
        .filter(|option| option.starts_with(spelling))
        .collect::<Vec<_>>();
    match matches.as_slice() {
        [option] => Ok(option),
        [] => Err(usage_error(format!("unrecognized arguments: {spelling}"))),
        _ => Err(usage_error(format!(
            "ambiguous option: {spelling} could match {}",
            matches.join(", ")
        ))),
    }
}

fn option_value(
    args: &mut impl Iterator<Item = String>,
    inline: Option<String>,
    option: &str,
) -> Result<String, String> {
    if let Some(value) = inline {
        return Ok(value);
    }
    match args.next() {
        Some(value) if !looks_like_option(&value) => Ok(value),
        _ => Err(usage_error(format!(
            "argument {option}: expected one argument"
        ))),
    }
}

fn looks_like_option(value: &str) -> bool {
    value.starts_with('-') && value != "-" && !is_negative_number(value)
}

fn is_negative_integer(value: &str) -> bool {
    let Some(digits) = value.strip_prefix('-') else {
        return false;
    };
    !digits.is_empty()
        && digits
            .chars()
            .all(|character| python_decimal_digit(character).is_some())
}

fn is_negative_number(value: &str) -> bool {
    if is_negative_integer(value) {
        return true;
    }
    let Some(number) = value.strip_prefix('-') else {
        return false;
    };
    let Some((whole, fraction)) = number.split_once('.') else {
        return false;
    };
    let whole_digits = whole
        .chars()
        .all(|character| python_decimal_digit(character).is_some());
    let fraction_digits = fraction
        .chars()
        .all(|character| python_decimal_digit(character).is_some());
    whole_digits && fraction_digits && (!whole.is_empty() || !fraction.is_empty())
}

fn usage_error(message: String) -> String {
    format!("{USAGE}ozagia-view: error: {message}\n")
}

fn repo_root() -> Result<PathBuf, String> {
    if let Some(root) = env::var_os("OZAGIA_ROOT") {
        return resolve_root(PathBuf::from(root));
    }
    let cwd = env::current_dir().map_err(|e| e.to_string())?;
    let git_root = std::process::Command::new("git")
        .args(["-C", &cwd.to_string_lossy(), "rev-parse", "--show-toplevel"])
        .output();
    if let Ok(output) = git_root {
        if output.status.success() {
            if let Ok(root) = String::from_utf8(output.stdout) {
                return resolve_root(PathBuf::from(root.trim()));
            }
        }
    }
    resolve_root(cwd)
}

fn resolve_root(path: PathBuf) -> Result<PathBuf, String> {
    if let Ok(root) = path.canonicalize() {
        return Ok(root);
    }
    let absolute = if path.is_absolute() {
        path
    } else {
        env::current_dir().map_err(|e| e.to_string())?.join(path)
    };
    let mut normalized = PathBuf::new();
    for component in absolute.components() {
        match component {
            std::path::Component::CurDir => {}
            std::path::Component::ParentDir => {
                normalized.pop();
            }
            other => normalized.push(other.as_os_str()),
        }
    }
    Ok(normalized)
}

fn normalize_absolute_path(path: PathBuf) -> io::Result<PathBuf> {
    let absolute = if path.is_absolute() {
        path
    } else {
        env::current_dir()?.join(path)
    };
    let mut normalized = PathBuf::new();
    for component in absolute.components() {
        match component {
            std::path::Component::CurDir => {}
            std::path::Component::ParentDir => {
                normalized.pop();
            }
            other => normalized.push(other.as_os_str()),
        }
    }
    Ok(normalized)
}

fn emit(text: &str, output: Option<&Path>) -> io::Result<()> {
    if let Some(path) = output {
        if let Some(parent) = path
            .parent()
            .filter(|parent| !parent.as_os_str().is_empty())
        {
            fs::create_dir_all(parent)?;
        }
        let parent = path
            .parent()
            .filter(|parent| !parent.as_os_str().is_empty())
            .unwrap_or_else(|| Path::new("."));
        let name = path.file_name().ok_or_else(|| {
            io::Error::new(io::ErrorKind::InvalidInput, "output path has no filename")
        })?;
        let mut temporary = None;
        let mut file = None;
        for _ in 0..128 {
            let sequence = TEMP_FILE_SEQUENCE.fetch_add(1, Ordering::Relaxed);
            let candidate = parent.join(format!(
                ".{}.ozagia-{}-{sequence}.tmp",
                name.to_string_lossy(),
                std::process::id()
            ));
            match OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&candidate)
            {
                Ok(created) => {
                    temporary = Some(candidate);
                    file = Some(created);
                    break;
                }
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(error) => return Err(error),
            }
        }
        let temporary = temporary.ok_or_else(|| {
            io::Error::new(
                io::ErrorKind::AlreadyExists,
                "could not reserve temporary output file",
            )
        })?;
        let write_result = (|| {
            file.expect("reserved temporary output file")
                .write_all(text.as_bytes())?;
            fs::rename(&temporary, path)
        })();
        if write_result.is_err() {
            let _ = fs::remove_file(&temporary);
        }
        write_result
    } else {
        io::stdout().write_all(text.as_bytes())
    }
}

fn run() -> Result<(), String> {
    let args = parse_args()?;
    if args.help {
        print!("{HELP}");
        return Ok(());
    }
    let root = match args.root {
        Some(root) => resolve_root(root)?,
        None => repo_root()?,
    };
    let format = args.format.as_deref().unwrap_or("json");
    let mut apertures = builtin_apertures().map_err(|error| error.to_string())?;
    apertures.extend(repo_apertures(&root).map_err(|e| e.to_string())?);
    if args.list {
        let listing: Vec<Value> = apertures
            .values()
            .map(|definition| {
                json!({
                    "description": definition["description"],
                    "grain": definition["grain"],
                    "id": definition["id"],
                    "layout": definition["render"]["layout"],
                    "title": definition["title"]
                })
            })
            .collect();
        let text = if format == "json" {
            serde_json::to_string_pretty(&listing).map_err(|e| e.to_string())? + "\n"
        } else {
            listing
                .iter()
                .map(|item| {
                    format!(
                        "{:<14} {:<9} {} — {}",
                        item["id"].as_str().unwrap_or(""),
                        item["layout"].as_str().unwrap_or(""),
                        item["title"].as_str().unwrap_or(""),
                        item["description"].as_str().unwrap_or("")
                    )
                })
                .collect::<Vec<_>>()
                .join("\n")
                + "\n"
        };
        return emit(&text, None).map_err(|e| e.to_string());
    }
    if args.depth.is_some_and(|depth| depth.negative) {
        return Err("--depth must be >= 0".into());
    }
    let graph_path = args
        .graph
        .map(|path| {
            if path.is_absolute() {
                path
            } else {
                env::current_dir()
                    .unwrap_or_else(|_| PathBuf::from("."))
                    .join(path)
            }
        })
        .unwrap_or_else(|| {
            if let Some(state) = env::var_os("OZAGIA_STATE_DIR") {
                let state = PathBuf::from(state);
                let state = if state.is_absolute() {
                    state
                } else {
                    root.join(state)
                };
                state.join("graph.json")
            } else {
                root.join(".ozagia/graph.json")
            }
        });
    let graph_path = normalize_absolute_path(graph_path).map_err(|error| error.to_string())?;
    let (graph_read_root, graph_relative) = if graph_path.starts_with(&root) {
        (
            root.clone(),
            graph_path
                .strip_prefix(&root)
                .expect("prefix checked")
                .to_path_buf(),
        )
    } else {
        let parent = graph_path
            .parent()
            .ok_or_else(|| "invalid --graph path".to_owned())?;
        let filename = graph_path
            .file_name()
            .ok_or_else(|| "invalid --graph path".to_owned())?;
        (parent.to_path_buf(), PathBuf::from(filename))
    };
    let graph = read_graph(&graph_read_root, &graph_relative, MAX_GRAPH_BYTES)
        .map_err(|e| e.to_string())?;
    let aperture_id = args.aperture.as_deref().unwrap_or("architecture");
    let aperture = apertures.get(aperture_id).ok_or_else(|| {
        format!(
            "unknown aperture: {} (available: {})",
            python_repr(aperture_id),
            apertures.keys().cloned().collect::<Vec<_>>().join(", ")
        )
    })?;
    let view = build_view(
        &graph,
        aperture,
        &ViewOptions {
            root: Some(root.to_string_lossy().into_owned()),
            depth: args.depth.map(|depth| json!(depth.value)),
            scope_root: args.node.map(Value::String),
            source: Some(graph_path.to_string_lossy().into_owned()),
        },
    )
    .map_err(|e| e.to_string())?;
    let rendered = if format == "html" {
        render_html(
            &view,
            Some(&format!(
                "{} view",
                aperture["title"].as_str().unwrap_or("")
            )),
        )
        .map_err(|e| e.to_string())?
    } else {
        render_json(&view).map_err(|e| e.to_string())?
    };
    emit(&rendered, args.out.as_deref()).map_err(|e| e.to_string())
}

fn python_repr(value: &str) -> String {
    let quote = if value.contains('\'') && !value.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut result = String::from(quote);
    for character in value.chars() {
        match character {
            '\\' => result.push_str("\\\\"),
            character if character == quote => {
                result.push('\\');
                result.push(character);
            }
            '\n' => result.push_str("\\n"),
            '\r' => result.push_str("\\r"),
            '\t' => result.push_str("\\t"),
            character if character.is_control() => {
                result.push_str(&format!("\\u{:04x}", character as u32));
            }
            character => result.push(character),
        }
    }
    result.push(quote);
    result
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            if error.starts_with("usage: ozagia-view ") {
                eprint!("{error}");
            } else {
                eprintln!("error: {error}");
            }
            ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::{
        emit, parse_python_depth, parse_python_depth_with_limit, DepthParseError,
        DEFAULT_PYTHON_INT_MAX_STR_DIGITS,
    };
    use std::{
        fs,
        time::{SystemTime, UNIX_EPOCH},
    };

    #[test]
    fn depth_parser_matches_python_decimal_integer_bounds_and_separators() {
        assert_eq!(parse_python_depth("  +1_000  ").unwrap().value, 1000);
        assert_eq!(parse_python_depth("١٢٣").unwrap().value, 123);
        assert_eq!(parse_python_depth("１２３").unwrap().value, 123);
        assert_eq!(parse_python_depth("\u{a0}7\u{a0}").unwrap().value, 7);
        assert!(!parse_python_depth("-0").unwrap().negative);
        assert!(
            parse_python_depth("-999999999999999999999999")
                .unwrap()
                .negative
        );
        assert_eq!(
            parse_python_depth(&"9".repeat(400)).unwrap().value,
            usize::MAX
        );
        assert!(matches!(
            parse_python_depth(&"9".repeat(DEFAULT_PYTHON_INT_MAX_STR_DIGITS + 1)),
            Err(DepthParseError::TooManyDigits)
        ));
        assert!(matches!(
            parse_python_depth_with_limit(&"9".repeat(641), Some(640)),
            Err(DepthParseError::TooManyDigits)
        ));
        assert!(parse_python_depth_with_limit(&"9".repeat(5_000), None).is_ok());
        for invalid in ["", "_1", "1_", "1__0", "+_1", "1.0"] {
            assert!(parse_python_depth(invalid).is_err(), "{invalid:?}");
        }
    }

    #[test]
    fn argparse_value_boundary_preserves_negative_numbers_and_rejects_options() {
        assert!(!super::looks_like_option("-"));
        assert!(!super::looks_like_option("-1"));
        assert!(!super::looks_like_option("-١"));
        assert!(!super::looks_like_option("-1.5"));
        assert!(!super::looks_like_option("-.5"));
        assert!(!super::looks_like_option("-1.0"));
        assert!(super::looks_like_option("-1e2"));
        assert!(super::looks_like_option("-1_2"));
        assert!(super::looks_like_option("-name"));
        assert!(super::looks_like_option("--root"));
    }

    #[cfg(unix)]
    #[test]
    fn output_does_not_follow_a_symlink_at_the_legacy_temp_path() {
        use std::os::unix::fs::symlink;

        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir =
            std::env::temp_dir().join(format!("ozagia-view-emit-{}-{nonce}", std::process::id()));
        fs::create_dir(&dir).unwrap();
        let output = dir.join("report.json");
        let legacy_temp = dir.join("report.json.tmp");
        let outside = dir.join("outside.txt");
        fs::write(&outside, "unchanged").unwrap();
        symlink(&outside, &legacy_temp).unwrap();

        emit("rendered", Some(&output)).unwrap();

        assert_eq!(fs::read_to_string(&output).unwrap(), "rendered");
        assert_eq!(fs::read_to_string(&outside).unwrap(), "unchanged");
        assert!(fs::symlink_metadata(&legacy_temp)
            .unwrap()
            .file_type()
            .is_symlink());
        fs::remove_dir_all(dir).unwrap();
    }
}
