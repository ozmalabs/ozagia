//! Report-domain contracts with explicit graph inputs and an opt-in file reader.

use std::{
    collections::{BTreeMap, BTreeSet},
    path::Path,
    str::FromStr,
};

use serde_json::{Map, Number, Value};

mod html;
mod view;

pub use html::render_html;
pub use view::{
    build_view, graph_kind, node_dates, read_graph, render_json, GraphReadError, ViewError,
    ViewOptions,
};

pub const SCHEMA_VERSION: u64 = 1;
const LAYOUTS: &[&str] = &["force", "layered", "timeline", "matrix", "table"];
const TRUNCATION: &[&str] = &["degree", "id"];
const DEFAULT_UNRESOLVED: &str = "other";
pub const MAX_APERTURE_SOURCE_FILES: usize = 128;
pub const MAX_APERTURE_SOURCE_BYTES: usize = 1024 * 1024;
pub const MAX_APERTURE_TOTAL_SOURCE_BYTES: usize = 4 * 1024 * 1024;

/// Return the validated built-in aperture definitions keyed by stable ID.
///
/// Definitions are embedded data, generated from the Python oracle and
/// validated here so callers do not need Python or repository filesystem
/// access to use the built-in report views.
pub fn builtin_apertures() -> BTreeMap<String, Value> {
    let definitions: Value =
        serde_json::from_str(include_str!("../fixtures/builtin-apertures.json"))
            .expect("embedded built-in aperture fixture is valid JSON");
    definitions
        .as_object()
        .expect("embedded built-in apertures form an object")
        .iter()
        .map(|(id, definition)| {
            let normalized = validate_aperture(definition)
                .expect("embedded built-in aperture passes validation");
            assert_eq!(normalized["id"], id.as_str());
            (id.clone(), normalized)
        })
        .collect()
}

/// Parse and apply repository aperture files supplied as `(path, bytes)`.
///
/// The caller owns secure root selection and directory enumeration and should
/// obtain bytes through a bounded filesystem read. This function filters
/// `.toml` sources, applies them in path order, fills an omitted ID from the
/// filename, recursively overlays tables on the matching built-in, and
/// validates the resulting definition. It caps inputs at 128 files, 1 MiB per
/// file and 4 MiB total.
pub fn repo_apertures_from_sources<I, P, B>(
    sources: I,
) -> Result<BTreeMap<String, Value>, ApertureError>
where
    I: IntoIterator<Item = (P, B)>,
    P: Into<String>,
    B: AsRef<[u8]>,
{
    let mut sources = sources
        .into_iter()
        .map(|(path, bytes)| (path.into(), bytes))
        .filter(|(path, _)| path.ends_with(".toml"))
        .collect::<Vec<_>>();
    sources.sort_by(|left, right| left.0.cmp(&right.0));
    if sources.len() > MAX_APERTURE_SOURCE_FILES {
        return Err(error(
            "apertures",
            format!("exceeds {MAX_APERTURE_SOURCE_FILES} source files"),
        ));
    }

    let builtins = builtin_apertures();
    let mut output = BTreeMap::new();
    let mut total_bytes = 0usize;
    for (path, bytes) in sources {
        let bytes = bytes.as_ref();
        if bytes.len() > MAX_APERTURE_SOURCE_BYTES {
            return Err(ApertureError(format!(
                "{path}: exceeds the {MAX_APERTURE_SOURCE_BYTES}-byte read limit"
            )));
        }
        total_bytes = total_bytes.saturating_add(bytes.len());
        if total_bytes > MAX_APERTURE_TOTAL_SOURCE_BYTES {
            return Err(error(
                "apertures",
                format!("exceeds the {MAX_APERTURE_TOTAL_SOURCE_BYTES}-byte total limit"),
            ));
        }
        let source = std::str::from_utf8(bytes)
            .map_err(|error| ApertureError(format!("{path}: {error}")))?;
        let parsed: toml::Value =
            toml::from_str(source).map_err(|error| ApertureError(format!("{path}: {error}")))?;
        let mut definition = toml_to_json(parsed);
        let data = definition
            .as_object_mut()
            .ok_or_else(|| error("aperture", "must be a table/object"))?;
        if !data.contains_key("id") {
            let stem = Path::new(&path)
                .file_stem()
                .and_then(|stem| stem.to_str())
                .ok_or_else(|| ApertureError(format!("{path}: invalid aperture filename")))?;
            data.insert("id".to_owned(), Value::String(stem.to_owned()));
        }
        let base = data
            .get("id")
            .and_then(Value::as_str)
            .and_then(|id| builtins.get(id))
            .cloned()
            .unwrap_or_else(|| Value::Object(Map::new()));
        definition = merge_json(&base, &definition);
        let definition = validate_aperture(&definition)
            .map_err(|error| ApertureError(format!("{path}: {error}")))?;
        output.insert(definition["id"].as_str().unwrap().to_owned(), definition);
    }
    Ok(output)
}

/// Discover and load repository apertures below `root` using bounded,
/// no-follow filesystem operations. A missing aperture directory yields an
/// empty map. The Unix backend rejects symlinked path components; other
/// platforms currently fail closed through `ozagia-fs`.
pub fn repo_apertures(root: impl AsRef<Path>) -> Result<BTreeMap<String, Value>, ApertureError> {
    use std::ffi::OsStr;

    let root = root.as_ref();
    let directory = root.join("ozagia/apertures");
    let names = match ozagia_fs::read_dir_names(root, &directory, 4096) {
        Ok(names) => names,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            return Ok(BTreeMap::new());
        }
        Err(error) => {
            return Err(ApertureError(format!("{}: {error}", directory.display())));
        }
    };

    let mut sources = Vec::new();
    let mut total_bytes = 0usize;
    for name in names {
        if Path::new(&name).extension() != Some(OsStr::new("toml")) {
            continue;
        }
        if sources.len() >= MAX_APERTURE_SOURCE_FILES {
            return Err(error(
                "apertures",
                format!("exceeds {MAX_APERTURE_SOURCE_FILES} source files"),
            ));
        }
        let file_name = name
            .to_str()
            .ok_or_else(|| error("apertures", "source filename is not valid UTF-8"))?;
        let path = directory.join(&name);
        let bytes = ozagia_fs::read_bytes(root, &path, MAX_APERTURE_SOURCE_BYTES as i64)
            .map_err(|error| ApertureError(format!("{}: {error}", path.display())))?;
        total_bytes = total_bytes.saturating_add(bytes.len());
        if total_bytes > MAX_APERTURE_TOTAL_SOURCE_BYTES {
            return Err(error(
                "apertures",
                format!("exceeds the {MAX_APERTURE_TOTAL_SOURCE_BYTES}-byte total limit"),
            ));
        }
        sources.push((file_name.to_owned(), bytes));
    }
    repo_apertures_from_sources(sources)
}

fn merge_json(base: &Value, override_value: &Value) -> Value {
    match (base.as_object(), override_value.as_object()) {
        (Some(base), Some(override_object)) => {
            let mut merged = base.clone();
            for (key, value) in override_object {
                let next = match merged.get(key) {
                    Some(existing) => merge_json(existing, value),
                    None => value.clone(),
                };
                merged.insert(key.clone(), next);
            }
            Value::Object(merged)
        }
        _ => override_value.clone(),
    }
}

fn toml_to_json(value: toml::Value) -> Value {
    match value {
        toml::Value::String(value) => Value::String(value),
        toml::Value::Integer(value) => Value::Number(value.into()),
        toml::Value::Float(value) => serde_json::Number::from_f64(value)
            .map(Value::Number)
            .unwrap_or_else(|| Value::Object(Map::new())),
        toml::Value::Boolean(value) => Value::Bool(value),
        // Python tomllib returns date/time objects, which aperture fields
        // reject. Keep a non-string/non-number JSON shape instead of turning
        // them into strings during serde conversion.
        toml::Value::Datetime(_) => Value::Object(Map::new()),
        toml::Value::Array(values) => Value::Array(values.into_iter().map(toml_to_json).collect()),
        toml::Value::Table(values) => Value::Object(
            values
                .into_iter()
                .map(|(key, value)| (key, toml_to_json(value)))
                .collect(),
        ),
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ApertureError(String);

impl std::fmt::Display for ApertureError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.0)
    }
}

impl std::error::Error for ApertureError {}

fn error(field: &str, message: impl Into<String>) -> ApertureError {
    ApertureError(format!("{field}: {}", message.into()))
}

fn check_keys(
    data: &Map<String, Value>,
    allowed: &[&str],
    field: &str,
) -> Result<(), ApertureError> {
    let mut unknown = data
        .keys()
        .filter(|key| !allowed.contains(&key.as_str()))
        .cloned()
        .collect::<Vec<_>>();
    unknown.sort();
    if unknown.is_empty() {
        Ok(())
    } else {
        Err(error(
            field,
            format!("unknown key(s): {}", unknown.join(", ")),
        ))
    }
}

fn object<'a>(value: &'a Value, field: &str) -> Result<&'a Map<String, Value>, ApertureError> {
    value
        .as_object()
        .ok_or_else(|| error(field, "must be a table/object"))
}

fn string(
    value: Option<&Value>,
    field: &str,
    default: Option<&str>,
) -> Result<String, ApertureError> {
    let Some(value) = value else {
        return default
            .map(str::to_owned)
            .ok_or_else(|| error(field, "must be a string"));
    };
    let Some(value) = value.as_str() else {
        return Err(error(field, "must be a string"));
    };
    let value = value.trim();
    if value.is_empty() {
        return Err(error(field, "must be non-empty"));
    }
    Ok(value.to_owned())
}

fn string_list(value: Option<&Value>, field: &str) -> Result<Value, ApertureError> {
    let Some(value) = value else {
        return Ok(Value::Array(Vec::new()));
    };
    let Some(values) = value.as_array() else {
        return Err(error(field, "must be a list of strings"));
    };
    let mut output = BTreeSet::new();
    for (index, value) in values.iter().enumerate() {
        let Some(value) = value.as_str() else {
            return Err(error(
                &format!("{field}[{index}]"),
                "must be a non-empty string",
            ));
        };
        let value = value.trim();
        if value.is_empty() {
            return Err(error(
                &format!("{field}[{index}]"),
                "must be a non-empty string",
            ));
        }
        output.insert(value.to_owned());
    }
    Ok(Value::Array(
        output.into_iter().map(Value::String).collect(),
    ))
}

fn string_map(value: Option<&Value>, field: &str) -> Result<Value, ApertureError> {
    let empty = Map::new();
    let values = match value {
        Some(value) => object(value, field)?,
        None => &empty,
    };
    let mut output = BTreeMap::new();
    for (key, value) in values {
        let key = key.trim();
        if key.is_empty() {
            return Err(error(field, "keys must be non-empty strings"));
        }
        let Some(value) = value.as_str() else {
            return Err(error(
                &format!("{field}.{key}"),
                "must be a non-empty string",
            ));
        };
        let value = value.trim();
        if value.is_empty() {
            return Err(error(
                &format!("{field}.{key}"),
                "must be a non-empty string",
            ));
        }
        output.insert(key.to_owned(), Value::String(value.to_owned()));
    }
    Ok(Value::Object(output.into_iter().collect()))
}

fn integer_parts(value: &str, signed: bool) -> Option<(bool, String)> {
    let (negative, digits) = match value.strip_prefix('-') {
        Some(digits) if signed => (true, digits),
        Some("0") => (false, "0"),
        Some(_) => return None,
        None => (false, value),
    };
    if digits.is_empty() || !digits.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    let digits = digits.trim_start_matches('0');
    let digits = if digits.is_empty() { "0" } else { digits };
    Some((negative && digits != "0", digits.to_owned()))
}

fn integer_number(value: &str) -> Number {
    Number::from_str(value).expect("validated integer token")
}

fn below_minimum(digits: &str, minimum: u64) -> bool {
    let minimum = minimum.to_string();
    digits.len() < minimum.len() || (digits.len() == minimum.len() && digits < minimum.as_str())
}

fn integer(
    value: Option<&Value>,
    field: &str,
    default: u64,
    minimum: u64,
) -> Result<Number, ApertureError> {
    let Some(value) = value else {
        return Ok(Number::from(default));
    };
    if let Some(number) = value.as_number() {
        if let Some((false, digits)) = integer_parts(&number.to_string(), false) {
            if !below_minimum(&digits, minimum) {
                return Ok(integer_number(&digits));
            }
        }
    }
    Err(error(field, format!("must be an integer >= {minimum}")))
}

fn optional_integer(value: Option<&Value>, field: &str) -> Result<Value, ApertureError> {
    let Some(value) = value else {
        return Ok(Value::Null);
    };
    if value.is_null() {
        return Ok(Value::Null);
    }
    if let Some(number) = value.as_number() {
        if let Some((false, digits)) = integer_parts(&number.to_string(), false) {
            return Ok(Value::Number(integer_number(&digits)));
        }
    }
    Err(error(field, "must be an integer >= 0"))
}

fn python_repr(value: &str) -> String {
    let quote = if value.contains('\'') && !value.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut output = String::new();
    output.push(quote);
    for character in value.chars() {
        match character {
            '\\' => output.push_str("\\\\"),
            character if character == quote => {
                output.push('\\');
                output.push(character);
            }
            '\n' => output.push_str("\\n"),
            '\r' => output.push_str("\\r"),
            '\t' => output.push_str("\\t"),
            character => output.push(character),
        }
    }
    output.push(quote);
    output
}

/// Validate and normalize an aperture definition without changing its input.
///
/// This matches the pure `core/apertures.py::validate_aperture` contract. File
/// loading, repository overrides, built-ins and graph projection are separate
/// capabilities and are not provided here.
pub fn validate_aperture(data: &Value) -> Result<Value, ApertureError> {
    let data = object(data, "aperture")?;
    check_keys(
        data,
        &[
            "schema",
            "schema_version",
            "id",
            "title",
            "description",
            "resolves",
            "grain",
            "scope",
            "collapse",
            "render",
            "limits",
        ],
        "aperture",
    )?;

    let schema = match data.get("schema").or_else(|| data.get("schema_version")) {
        None => (false, SCHEMA_VERSION.to_string()),
        Some(value) => {
            let number = value
                .as_number()
                .ok_or_else(|| error("schema", "must be an integer"))?;
            integer_parts(&number.to_string(), true)
                .ok_or_else(|| error("schema", "must be an integer"))?
        }
    };
    if schema != (false, SCHEMA_VERSION.to_string()) {
        let (negative, version) = schema;
        let version = if negative {
            format!("-{version}")
        } else {
            version
        };
        return Err(error(
            "schema",
            format!("unsupported version {version}; expected {SCHEMA_VERSION}"),
        ));
    }

    let aperture_id = string(data.get("id"), "id", None)?;
    let mut id_chars = aperture_id.chars();
    let first_valid = id_chars
        .next()
        .is_some_and(|character| character.is_ascii_alphanumeric() || character == '_');
    if !first_valid
        || !id_chars.all(|character| {
            character.is_ascii_alphanumeric() || character == '_' || character == '-'
        })
    {
        return Err(error("id", "must be a slug (letters, digits, '_' and '-')"));
    }
    let title = string(data.get("title"), "title", None)?;
    let description = match data.get("description") {
        None => String::new(),
        Some(value) => value
            .as_str()
            .ok_or_else(|| error("description", "must be a string"))?
            .trim()
            .to_owned(),
    };

    let empty = Map::new();
    let resolves = match data.get("resolves") {
        Some(value) => object(value, "resolves")?,
        None => &empty,
    };
    check_keys(resolves, &["nodes", "edges", "attrs"], "resolves")?;
    let normalized_resolves = Value::Object(Map::from_iter([
        (
            "nodes".to_owned(),
            string_list(resolves.get("nodes"), "resolves.nodes")?,
        ),
        (
            "edges".to_owned(),
            string_list(resolves.get("edges"), "resolves.edges")?,
        ),
        (
            "attrs".to_owned(),
            string_list(resolves.get("attrs"), "resolves.attrs")?,
        ),
    ]));
    let grain = string(data.get("grain"), "grain", Some("node"))?;

    let scope = match data.get("scope") {
        Some(value) => object(value, "scope")?,
        None => &empty,
    };
    check_keys(
        scope,
        &["root", "depth", "node_types", "edge_types"],
        "scope",
    )?;
    let root = match scope.get("root") {
        None | Some(Value::Null) => Value::Null,
        Some(Value::String(value)) => {
            if value.is_empty() {
                return Err(error("scope.root", "must be a node id or null"));
            }
            Value::String(value.clone())
        }
        Some(Value::Number(value)) => match integer_parts(&value.to_string(), true) {
            Some((negative, digits)) => Value::String(if negative {
                format!("-{digits}")
            } else {
                digits
            }),
            None => return Err(error("scope.root", "must be a node id or null")),
        },
        _ => return Err(error("scope.root", "must be a node id or null")),
    };
    let normalized_scope = Value::Object(Map::from_iter([
        ("root".to_owned(), root),
        (
            "depth".to_owned(),
            optional_integer(scope.get("depth"), "scope.depth")?,
        ),
        (
            "node_types".to_owned(),
            string_list(scope.get("node_types"), "scope.node_types")?,
        ),
        (
            "edge_types".to_owned(),
            string_list(scope.get("edge_types"), "scope.edge_types")?,
        ),
    ]));

    let collapse = match data.get("collapse") {
        Some(value) => object(value, "collapse")?,
        None => &empty,
    };
    check_keys(
        collapse,
        &["unresolved", "groups", "by_attr", "labels"],
        "collapse",
    )?;
    let unresolved = string(
        collapse.get("unresolved"),
        "collapse.unresolved",
        Some(DEFAULT_UNRESOLVED),
    )?;
    if unresolved != DEFAULT_UNRESOLVED {
        return Err(error(
            "collapse.unresolved",
            format!("must be '{DEFAULT_UNRESOLVED}'; unresolved types are never renamed"),
        ));
    }
    let normalized_collapse = Value::Object(Map::from_iter([
        ("unresolved".to_owned(), Value::String(unresolved)),
        (
            "groups".to_owned(),
            string_map(collapse.get("groups"), "collapse.groups")?,
        ),
        (
            "by_attr".to_owned(),
            string_map(collapse.get("by_attr"), "collapse.by_attr")?,
        ),
        (
            "labels".to_owned(),
            string_map(collapse.get("labels"), "collapse.labels")?,
        ),
    ]));

    let render = match data.get("render") {
        Some(value) => object(value, "render")?,
        None => &empty,
    };
    check_keys(render, &["layout", "seed", "encoding"], "render")?;
    let layout = string(render.get("layout"), "render.layout", Some("force"))?;
    if !LAYOUTS.contains(&layout.as_str()) {
        return Err(error(
            "render.layout",
            format!(
                "{} is not one of {}",
                python_repr(&layout),
                LAYOUTS.join(", ")
            ),
        ));
    }
    let seed = integer(render.get("seed"), "render.seed", 7, 0)?;
    let encoding = match render.get("encoding") {
        Some(value) => object(value, "render.encoding")?,
        None => &empty,
    };
    check_keys(encoding, &["color", "size", "label"], "render.encoding")?;
    let normalized_encoding = Value::Object(Map::from_iter([
        (
            "color".to_owned(),
            Value::String(string(
                encoding.get("color"),
                "render.encoding.color",
                Some("group"),
            )?),
        ),
        (
            "size".to_owned(),
            Value::String(string(
                encoding.get("size"),
                "render.encoding.size",
                Some("weight"),
            )?),
        ),
        (
            "label".to_owned(),
            Value::String(string(
                encoding.get("label"),
                "render.encoding.label",
                Some("label"),
            )?),
        ),
    ]));

    let limits = match data.get("limits") {
        Some(value) => object(value, "limits")?,
        None => &empty,
    };
    check_keys(limits, &["max_nodes", "max_edges", "truncate"], "limits")?;
    let truncate = string(limits.get("truncate"), "limits.truncate", Some("degree"))?;
    if !TRUNCATION.contains(&truncate.as_str()) {
        return Err(error(
            "limits.truncate",
            format!(
                "{} is not one of {}",
                python_repr(&truncate),
                TRUNCATION.join(", ")
            ),
        ));
    }
    let normalized_limits = Value::Object(Map::from_iter([
        (
            "max_nodes".to_owned(),
            Value::Number(integer(
                limits.get("max_nodes"),
                "limits.max_nodes",
                500,
                1,
            )?),
        ),
        (
            "max_edges".to_owned(),
            Value::Number(integer(
                limits.get("max_edges"),
                "limits.max_edges",
                1500,
                1,
            )?),
        ),
        ("truncate".to_owned(), Value::String(truncate)),
    ]));

    Ok(Value::Object(Map::from_iter([
        (
            "schema".to_owned(),
            Value::Number(Number::from(SCHEMA_VERSION)),
        ),
        ("id".to_owned(), Value::String(aperture_id)),
        ("title".to_owned(), Value::String(title)),
        ("description".to_owned(), Value::String(description)),
        ("resolves".to_owned(), normalized_resolves),
        ("grain".to_owned(), Value::String(grain)),
        ("scope".to_owned(), normalized_scope),
        ("collapse".to_owned(), normalized_collapse),
        (
            "render".to_owned(),
            Value::Object(Map::from_iter([
                ("layout".to_owned(), Value::String(layout)),
                ("seed".to_owned(), Value::Number(seed)),
                ("encoding".to_owned(), normalized_encoding),
            ])),
        ),
        ("limits".to_owned(), normalized_limits),
    ])))
}
