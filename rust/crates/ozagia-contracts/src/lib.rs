//! Pure stable node-key formatting and lookup contracts.
use std::fmt;

const SEP: &str = "::";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum KeyError {
    EmptyKey,
    NotNodeKey(String),
}

impl fmt::Display for KeyError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::EmptyKey => f.write_str("empty key"),
            Self::NotNodeKey(key) => write!(f, "not a node key: {}", python_repr(key)),
        }
    }
}
impl std::error::Error for KeyError {}

fn python_repr(value: &str) -> String {
    let quote = if value.contains('\'') && !value.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut out = String::with_capacity(value.len() + 2);
    out.push(quote);
    for c in value.chars() {
        match c {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c == quote => {
                out.push('\\');
                out.push(c);
            }
            c if c.is_control() => out.push_str(&format!("\\x{:02x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push(quote);
    out
}

/// Format builder tuple components. `kind` is `symbol` or `sym` for symbol nodes.
pub fn format_key(kind: &str, parts: &[&str]) -> Result<String, KeyError> {
    if kind.is_empty() && parts.is_empty() {
        return Err(KeyError::EmptyKey);
    }
    let prefix = if kind == "symbol" { "sym" } else { kind };
    let mut out = String::from(prefix);
    out.push(':');
    out.push_str(&parts.join(SEP));
    Ok(out)
}

/// Parse a string key into its builder kind and string parts.
pub fn parse_key(key: &str) -> Result<(String, Vec<String>), KeyError> {
    let Some((prefix, rest)) = key.split_once(':') else {
        return Err(KeyError::NotNodeKey(key.to_owned()));
    };
    let kind = if prefix == "sym" { "symbol" } else { prefix }.to_owned();
    if rest.is_empty() {
        return Ok((kind, Vec::new()));
    }
    let parts: Vec<String> = if kind == "symbol" || kind == "test" {
        let (first, tail) = rest.split_once(SEP).unwrap_or((rest, ""));
        if rest.contains(SEP) {
            vec![first.to_owned(), tail.to_owned()]
        } else {
            vec![rest.to_owned()]
        }
    } else {
        rest.split(SEP).map(str::to_owned).collect()
    };
    Ok((kind, parts))
}

pub fn file_key(rel: &str) -> String {
    format_key("file", &[rel]).expect("nonempty kind")
}
pub fn symbol_key(rel: &str, qualname: &str) -> String {
    format_key("symbol", &[rel, qualname]).expect("nonempty kind")
}
pub fn test_key(rel: &str, qualname: &str) -> String {
    format_key("test", &[rel, qualname]).expect("nonempty kind")
}
pub fn text_key(rel: &str, start_line: i64, end_line: i64) -> String {
    format!("text:{rel}#L{}-L{}", start_line, end_line)
}

/// Return the repository file associated with a key, matching Python `key_file`.
pub fn key_file(key: &str) -> Option<String> {
    let (prefix, _, rest) = key
        .split_once(':')
        .map(|(a, b)| (a, true, b))
        .unwrap_or((key, false, ""));
    if !rest.is_empty()
        || prefix == "file"
        || prefix == "doc"
        || prefix == "sym"
        || prefix == "test"
        || prefix == "text"
    {
        match prefix {
            "file" | "doc" => {
                if rest.is_empty() {
                    None
                } else {
                    Some(rest.to_owned())
                }
            }
            "sym" | "test" => {
                let path = rest.split_once(SEP).map_or(rest, |(p, _)| p);
                if path.is_empty() {
                    None
                } else {
                    Some(path.to_owned())
                }
            }
            "text" => {
                let path = rest.split_once('#').map_or(rest, |(p, _)| p);
                if path.is_empty() {
                    None
                } else {
                    Some(path.to_owned())
                }
            }
            _ => None,
        }
    } else {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn shared_golden_fixtures() {
        let fixture = include_str!("../../../fixtures/key-contracts.tsv");
        let mut count = 0;
        for line in fixture
            .lines()
            .filter(|line| !line.is_empty() && !line.starts_with('#'))
        {
            let fields: Vec<&str> = line.split('|').collect();
            assert_eq!(fields.len(), 10, "bad fixture row: {line}");
            let (op, a, b, c, d) = (fields[0], fields[1], fields[2], fields[3], fields[4]);
            let expected = &fields[5..9];
            match op {
                "format" => {
                    let part_count: usize = d.parse().unwrap();
                    let parts = if part_count == 1 { vec![b] } else { vec![b, c] };
                    assert_eq!(format_key(a, &parts), Ok(fields[5].to_owned()), "{line}");
                }
                "format_error" => assert_eq!(
                    format_key("", &[]).unwrap_err().to_string(),
                    fields[9],
                    "{line}"
                ),
                "parse" => {
                    let (kind, parts) = parse_key(a).unwrap();
                    assert_eq!(kind, expected[0], "{line}");
                    let part_count: usize = d.parse().unwrap();
                    assert_eq!(
                        parts,
                        expected[1..1 + part_count]
                            .iter()
                            .map(|s| (*s).to_owned())
                            .collect::<Vec<_>>(),
                        "{line}"
                    );
                }
                "parse_error" => {
                    assert_eq!(parse_key(a).unwrap_err().to_string(), fields[9], "{line}")
                }
                "file_key" => assert_eq!(
                    key_file(a).as_deref(),
                    if fields[5] == "~" {
                        None
                    } else {
                        Some(fields[5])
                    },
                    "{line}"
                ),
                "text" => assert_eq!(
                    text_key(a, b.parse().unwrap(), c.parse().unwrap()),
                    fields[5],
                    "{line}"
                ),
                other => panic!("unknown fixture op {other}"),
            }
            count += 1;
        }
        assert_eq!(count, 21);
    }
}
