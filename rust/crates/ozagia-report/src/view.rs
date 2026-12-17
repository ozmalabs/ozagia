//! Deterministic graph projection over caller-supplied JSON data.

use std::{
    cmp::Ordering,
    collections::{BTreeMap, BTreeSet},
    fmt,
    path::Path,
};

use ozagia_fs::{read_bytes, ReadError as BoundedReadError};
use serde_json::{Map, Number, Value};

use crate::validate_aperture;

const VIEW_SCHEMA: u64 = 1;
const UNRESOLVED: &str = "other";
const RESERVED_NODE: &[&str] = &["id", "type", "attrs", "key"];
const RESERVED_EDGE: &[&str] = &["id", "src", "tgt", "type", "attrs"];
const LABEL_FIELDS: &[&str] = &[
    "label", "name", "title", "wording", "question", "summary", "path", "qualname",
];
const DATE_FIELDS: &[&str] = &[
    "date",
    "day",
    "created_at",
    "updated_at",
    "at",
    "timestamp",
    "head_date",
];
// Unicode 15.0 codepoint ranges for Python's str.isdigit() property.
const PYTHON_DIGIT_RANGES: &[(u32, u32)] = &[
    (0x30, 0x39),
    (0xB2, 0xB3),
    (0xB9, 0xB9),
    (0x660, 0x669),
    (0x6F0, 0x6F9),
    (0x7C0, 0x7C9),
    (0x966, 0x96F),
    (0x9E6, 0x9EF),
    (0xA66, 0xA6F),
    (0xAE6, 0xAEF),
    (0xB66, 0xB6F),
    (0xBE6, 0xBEF),
    (0xC66, 0xC6F),
    (0xCE6, 0xCEF),
    (0xD66, 0xD6F),
    (0xDE6, 0xDEF),
    (0xE50, 0xE59),
    (0xED0, 0xED9),
    (0xF20, 0xF29),
    (0x1040, 0x1049),
    (0x1090, 0x1099),
    (0x1369, 0x1371),
    (0x17E0, 0x17E9),
    (0x1810, 0x1819),
    (0x1946, 0x194F),
    (0x19D0, 0x19DA),
    (0x1A80, 0x1A89),
    (0x1A90, 0x1A99),
    (0x1B50, 0x1B59),
    (0x1BB0, 0x1BB9),
    (0x1C40, 0x1C49),
    (0x1C50, 0x1C59),
    (0x2070, 0x2070),
    (0x2074, 0x2079),
    (0x2080, 0x2089),
    (0x2460, 0x2468),
    (0x2474, 0x247C),
    (0x2488, 0x2490),
    (0x24EA, 0x24EA),
    (0x24F5, 0x24FD),
    (0x24FF, 0x24FF),
    (0x2776, 0x277E),
    (0x2780, 0x2788),
    (0x278A, 0x2792),
    (0xA620, 0xA629),
    (0xA8D0, 0xA8D9),
    (0xA900, 0xA909),
    (0xA9D0, 0xA9D9),
    (0xA9F0, 0xA9F9),
    (0xAA50, 0xAA59),
    (0xABF0, 0xABF9),
    (0xFF10, 0xFF19),
    (0x104A0, 0x104A9),
    (0x10A40, 0x10A43),
    (0x10D30, 0x10D39),
    (0x10E60, 0x10E68),
    (0x11052, 0x1105A),
    (0x11066, 0x1106F),
    (0x110F0, 0x110F9),
    (0x11136, 0x1113F),
    (0x111D0, 0x111D9),
    (0x112F0, 0x112F9),
    (0x11450, 0x11459),
    (0x114D0, 0x114D9),
    (0x11650, 0x11659),
    (0x116C0, 0x116C9),
    (0x11730, 0x11739),
    (0x118E0, 0x118E9),
    (0x11950, 0x11959),
    (0x11C50, 0x11C59),
    (0x11D50, 0x11D59),
    (0x11DA0, 0x11DA9),
    (0x11F50, 0x11F59),
    (0x16A60, 0x16A69),
    (0x16AC0, 0x16AC9),
    (0x16B50, 0x16B59),
    (0x1D7CE, 0x1D7FF),
    (0x1E140, 0x1E149),
    (0x1E2F0, 0x1E2F9),
    (0x1E4F0, 0x1E4F9),
    (0x1E950, 0x1E959),
    (0x1F100, 0x1F10A),
    (0x1FBF0, 0x1FBF9),
];
const PALETTE: &[&str] = &[
    "#2f7d6d", "#c0504d", "#3b6ea5", "#b07d2b", "#6b5b95", "#2c7a7b", "#a0522d", "#5b6b73",
    "#8c6d31", "#4a7c59", "#9c4f96", "#4f6d8f", "#bc7a3b", "#6f8f3f", "#8f4f4f",
];

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ViewError(pub(crate) String);

/// Failure category when reading one explicitly selected graph file.
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum GraphReadError {
    NotFound { path: String },
    Read { path: String, message: String },
    InvalidJson { path: String, message: String },
    NotObject { path: String },
    OutsideRoot { path: String },
    TooLarge { path: String, limit: i64 },
    InvalidLimit { path: String },
}

impl fmt::Display for GraphReadError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NotFound { path } => write!(
                formatter,
                "no graph at {path}; build the index first or pass --graph"
            ),
            Self::Read { path, message } => {
                write!(formatter, "cannot read graph at {path}: {message}")
            }
            Self::InvalidJson { path, message } => {
                write!(formatter, "graph at {path} is not valid JSON: {message}")
            }
            Self::NotObject { path } => {
                write!(formatter, "graph at {path} must be a JSON object")
            }
            Self::OutsideRoot { path } => {
                write!(formatter, "graph path is outside the selected root: {path}")
            }
            Self::TooLarge { path, limit } => {
                write!(
                    formatter,
                    "graph at {path} exceeds the {limit}-byte read limit"
                )
            }
            Self::InvalidLimit { path } => {
                write!(formatter, "graph at {path} has a negative read limit")
            }
        }
    }
}

impl std::error::Error for GraphReadError {}

fn python_utf8_error(error: &std::str::Utf8Error, bytes: &[u8]) -> String {
    let start = error.valid_up_to();
    let (end, reason) = match error.error_len() {
        Some(length) => {
            let end = (start + length).min(bytes.len());
            let lead = bytes[start];
            let expected = if (0xC2..=0xDF).contains(&lead) {
                2
            } else if (0xE0..=0xEF).contains(&lead) {
                3
            } else if (0xF0..=0xF4).contains(&lead) {
                4
            } else {
                1
            };
            let reason = if expected == 1 {
                "invalid start byte"
            } else {
                "invalid continuation byte"
            };
            (end, reason)
        }
        None => (bytes.len(), "unexpected end of data"),
    };
    if end - start == 1 {
        format!(
            "'utf-8' codec can't decode byte 0x{:02x} in position {start}: {reason}",
            bytes[start]
        )
    } else {
        format!(
            "'utf-8' codec can't decode bytes in position {start}-{last}: {reason}",
            last = end - 1
        )
    }
}

fn json_error_byte_offset(text: &str, error: &serde_json::Error) -> usize {
    let line_start = if error.line() <= 1 {
        0
    } else {
        text.match_indices('\n')
            .nth(error.line().saturating_sub(2))
            .map(|(index, _)| index + 1)
            .unwrap_or(text.len())
    };
    let column = error.column();
    let offset = if error.is_eof() {
        line_start.saturating_add(column)
    } else {
        line_start.saturating_add(column.saturating_sub(1))
    };
    offset.min(text.len())
}

fn byte_offset_to_char(text: &str, mut offset: usize) -> usize {
    while !text.is_char_boundary(offset) {
        offset = offset.saturating_sub(1);
    }
    text[..offset].chars().count()
}

fn container_before(text: &str, position: usize) -> Option<char> {
    let mut stack = Vec::new();
    let mut in_string = false;
    let mut escaped = false;
    for character in text.chars().take(position) {
        if in_string {
            if escaped {
                escaped = false;
            } else if character == '\\' {
                escaped = true;
            } else if character == '"' {
                in_string = false;
            }
            continue;
        }
        match character {
            '"' => in_string = true,
            '{' | '[' => stack.push(character),
            '}' => {
                if stack.last() == Some(&'{') {
                    stack.pop();
                }
            }
            ']' => {
                if stack.last() == Some(&'[') {
                    stack.pop();
                }
            }
            _ => {}
        }
    }
    stack.last().copied()
}

fn value_token_start(text: &str, position: usize) -> usize {
    let mut boundary = 0;
    let mut in_string = false;
    let mut escaped = false;
    for (index, character) in text.chars().take(position).enumerate() {
        if in_string {
            if escaped {
                escaped = false;
            } else if character == '\\' {
                escaped = true;
            } else if character == '"' {
                in_string = false;
            }
            continue;
        }
        match character {
            '"' => in_string = true,
            ':' | '[' | ',' => boundary = index + 1,
            _ => {}
        }
    }
    for character in text
        .chars()
        .skip(boundary)
        .take(position.saturating_sub(boundary))
    {
        if !character.is_whitespace() {
            break;
        }
        boundary += 1;
    }
    boundary
}

fn unclosed_string_start(text: &str) -> Option<usize> {
    let mut in_string = false;
    let mut escaped = false;
    let mut start = 0;
    for (index, character) in text.chars().enumerate() {
        if in_string {
            if escaped {
                escaped = false;
            } else if character == '\\' {
                escaped = true;
            } else if character == '"' {
                in_string = false;
            }
        } else if character == '"' {
            in_string = true;
            start = index;
        }
    }
    in_string.then_some(start)
}

fn invalid_unicode_escape_position(text: &str) -> Option<usize> {
    let mut in_string = false;
    let mut characters = text.chars().enumerate().peekable();
    while let Some((index, character)) = characters.next() {
        if !in_string {
            if character == '"' {
                in_string = true;
            }
            continue;
        }
        match character {
            '"' => in_string = false,
            '\\' => match characters.next() {
                Some((_, 'u')) => {
                    for _ in 0..4 {
                        match characters.next() {
                            Some((_, digit)) if digit.is_ascii_hexdigit() => {}
                            _ => return Some(index + 1),
                        }
                    }
                }
                Some(_) => {}
                None => return None,
            },
            _ => {}
        }
    }
    None
}

fn malformed_number_suffix(text: &str, start: usize) -> Option<usize> {
    let mut index = start;
    let mut characters = text.chars().skip(start).peekable();
    if characters.peek() == Some(&'-') {
        characters.next();
        index += 1;
    }
    match characters.next()? {
        '0' => index += 1,
        '1'..='9' => {
            index += 1;
            while characters
                .peek()
                .is_some_and(|character| character.is_ascii_digit())
            {
                characters.next();
                index += 1;
            }
        }
        _ => return None,
    }
    if characters.peek() == Some(&'.') {
        let decimal = index;
        characters.next();
        index += 1;
        let first_fraction_digit = index;
        while characters
            .peek()
            .is_some_and(|character| character.is_ascii_digit())
        {
            characters.next();
            index += 1;
        }
        if index == first_fraction_digit {
            index = decimal;
            characters = text.chars().skip(index).peekable();
        }
    }
    if matches!(characters.peek(), Some('e' | 'E')) {
        let exponent = index;
        characters.next();
        index += 1;
        if matches!(characters.peek(), Some('+' | '-')) {
            characters.next();
            index += 1;
        }
        let first_exponent_digit = index;
        while characters
            .peek()
            .is_some_and(|character| character.is_ascii_digit())
        {
            characters.next();
            index += 1;
        }
        if index == first_exponent_digit {
            index = exponent;
            characters = text.chars().skip(index).peekable();
        }
    }
    let next = characters.peek().copied()?;
    if next.is_whitespace() || matches!(next, ',' | ']' | '}') {
        return None;
    }
    Some(index)
}

fn python_error_at(text: &str, message: &str, position: usize) -> String {
    let mut line = 1;
    let mut column = 1;
    for character in text.chars().take(position) {
        if character == '\n' {
            line += 1;
            column = 1;
        } else {
            column += 1;
        }
    }
    format!("{message}: line {line} column {column} (char {position})")
}

fn python_json_error(text: &str, error: &serde_json::Error) -> String {
    let raw = error.to_string();
    let serde_message = raw.split(" at line ").next().unwrap_or(&raw);
    let mut position = byte_offset_to_char(text, json_error_byte_offset(text, error));
    if let Some(invalid_escape) = invalid_unicode_escape_position(text) {
        return python_error_at(text, "Invalid \\uXXXX escape", invalid_escape);
    }
    if serde_message == "key must be a string" {
        return python_error_at(
            text,
            "Expecting property name enclosed in double quotes",
            position,
        );
    }
    if serde_message == "invalid number" {
        let start = value_token_start(text, position);
        let mut tail = text.chars().skip(start);
        if tail.next() == Some('-') && !tail.next().is_some_and(|ch| ch.is_ascii_digit()) {
            return python_error_at(text, "Expecting value", start);
        }
    }
    if (serde_message.starts_with("EOF while parsing a value") || serde_message == "expected value")
        && matches!(container_before(text, position), Some('{'))
        && text
            .chars()
            .rev()
            .find(|ch| !ch.is_whitespace())
            .is_some_and(|ch| matches!(ch, '{' | ','))
    {
        return python_error_at(
            text,
            "Expecting property name enclosed in double quotes",
            position,
        );
    }
    if serde_message == "invalid number"
        || serde_message == "expected value"
        || serde_message.starts_with("EOF while parsing a value")
    {
        let start = value_token_start(text, position);
        let tail = text.chars().skip(start).take(5).collect::<String>();
        if ["n", "nu", "nul", "t", "tr", "tru", "f", "fa", "fal", "fals"].contains(&tail.as_str()) {
            return python_error_at(text, "Expecting value", start);
        }
        if let Some(extra_data_position) = malformed_number_suffix(text, start) {
            let message = if container_before(text, extra_data_position).is_some() {
                "Expecting ',' delimiter"
            } else {
                "Extra data"
            };
            return python_error_at(text, message, extra_data_position);
        }
    }
    let message = if serde_message.starts_with("EOF while parsing a value")
        || serde_message == "expected value"
        || serde_message == "expected ident"
    {
        if serde_message == "expected ident" {
            position = value_token_start(text, position);
        }
        "Expecting value"
    } else if serde_message.starts_with("EOF while parsing a string") {
        position = unclosed_string_start(text).unwrap_or(position);
        "Unterminated string starting at"
    } else if serde_message.starts_with("EOF while parsing an object") {
        let last = text
            .chars()
            .rev()
            .find(|character| !character.is_whitespace());
        match last {
            Some('{') | Some(',') if container_before(text, position) == Some('{') => {
                "Expecting property name enclosed in double quotes"
            }
            Some('"') => {
                let last_boundary = text
                    .chars()
                    .take(position)
                    .enumerate()
                    .filter(|(_, character)| matches!(character, '{' | ',' | ':'))
                    .map(|(index, character)| (index, character))
                    .last();
                if last_boundary.is_some_and(|(_, character)| character != ':') {
                    "Expecting ':' delimiter"
                } else {
                    "Expecting ',' delimiter"
                }
            }
            _ => "Expecting ',' delimiter",
        }
    } else if serde_message.starts_with("EOF while parsing a list") {
        let last = text
            .chars()
            .rev()
            .find(|character| !character.is_whitespace());
        if matches!(last, Some('[') | Some(',')) {
            "Expecting value"
        } else {
            "Expecting ',' delimiter"
        }
    } else if serde_message == "trailing comma" {
        if container_before(text, position) == Some('{') {
            "Expecting property name enclosed in double quotes"
        } else {
            "Expecting value"
        }
    } else if serde_message == "trailing characters" {
        "Extra data"
    } else if serde_message == "expected `:`" {
        "Expecting ':' delimiter"
    } else if serde_message == "expected `,` or `}`" || serde_message == "expected `,` or `]`" {
        "Expecting ',' delimiter"
    } else if serde_message == "invalid escape" {
        let mut slash = position;
        while slash > 0 && text.chars().nth(slash - 1) != Some('\\') {
            slash -= 1;
        }
        position = slash.saturating_sub(1);
        "Invalid \\escape"
    } else {
        return raw;
    };
    python_error_at(text, message, position)
}

impl std::fmt::Display for ViewError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.0)
    }
}

impl std::error::Error for ViewError {}

pub(crate) fn fail(message: impl Into<String>) -> ViewError {
    ViewError(message.into())
}

/// Read and decode a graph from an explicit root-relative path and byte limit.
/// This helper does no default-path discovery or graph store access.
pub fn read_graph(
    root: impl AsRef<Path>,
    relative_path: impl AsRef<Path>,
    max_bytes: i64,
) -> Result<Value, GraphReadError> {
    let root = root.as_ref();
    let relative_path = relative_path.as_ref();
    let selected_path = if relative_path.is_absolute() {
        relative_path.to_path_buf()
    } else {
        root.join(relative_path)
    };
    let display = selected_path.display().to_string();
    let bytes = read_bytes(root, &selected_path, max_bytes).map_err(|error| match error {
        BoundedReadError::NegativeLimit => GraphReadError::InvalidLimit {
            path: display.clone(),
        },
        BoundedReadError::ExceededLimit => GraphReadError::TooLarge {
            path: display.clone(),
            limit: max_bytes,
        },
        BoundedReadError::Io(error) if error.kind() == std::io::ErrorKind::NotFound => {
            GraphReadError::NotFound {
                path: display.clone(),
            }
        }
        BoundedReadError::Io(error)
            if matches!(
                error.to_string().as_str(),
                "path outside repository" | "invalid repository path"
            ) =>
        {
            GraphReadError::OutsideRoot {
                path: display.clone(),
            }
        }
        BoundedReadError::IsDirectory { raw_os_error } => GraphReadError::Read {
            path: display.clone(),
            message: format!("[Errno {raw_os_error}] Is a directory: '{display}'"),
        },
        BoundedReadError::Io(error) => GraphReadError::Read {
            path: display.clone(),
            message: error.to_string(),
        },
    })?;
    let text = String::from_utf8(bytes).map_err(|error| {
        let message = python_utf8_error(&error.utf8_error(), error.as_bytes());
        GraphReadError::Read {
            path: display.clone(),
            message,
        }
    })?;
    let json_whitespace = |character| matches!(character, ' ' | '\t' | '\n' | '\r');
    if matches!(
        text.trim_matches(json_whitespace),
        "NaN" | "Infinity" | "-Infinity"
    ) {
        return Err(GraphReadError::NotObject { path: display });
    }
    let graph: Value =
        serde_json::from_str(&text).map_err(|error| GraphReadError::InvalidJson {
            path: display.clone(),
            message: python_json_error(&text, &error),
        })?;
    if !graph.is_object() {
        return Err(GraphReadError::NotObject { path: display });
    }
    Ok(graph)
}

/// Optional caller inputs to the pure projection. `root` is metadata only;
/// this function never reads a checkout or graph file.
#[derive(Clone, Debug, Default)]
pub struct ViewOptions {
    pub root: Option<String>,
    pub depth: Option<Value>,
    pub scope_root: Option<Value>,
    pub source: Option<String>,
}

#[derive(Clone, Debug)]
struct Node {
    id: String,
    raw_type: String,
    display_type: String,
    label: String,
    attrs: Value,
    key: String,
}

#[derive(Clone, Debug)]
struct Edge {
    id: String,
    src: String,
    tgt: String,
    raw_type: String,
    display_type: String,
    attrs: Value,
}

fn data_object<'a>(value: &'a Value) -> Result<&'a Map<String, Value>, ViewError> {
    value
        .as_object()
        .ok_or_else(|| fail("graph must be a JSON object"))
}

fn truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(value) => *value,
        Value::Number(value) => value.as_f64().map(|number| number != 0.0).unwrap_or(true),
        Value::String(value) => !value.is_empty(),
        Value::Array(values) => !values.is_empty(),
        Value::Object(values) => !values.is_empty(),
    }
}

fn py_string(value: &Value) -> String {
    match value {
        Value::Null => "None".to_owned(),
        Value::Bool(true) => "True".to_owned(),
        Value::Bool(false) => "False".to_owned(),
        Value::Number(value) => value.to_string(),
        Value::String(value) => value.clone(),
        Value::Array(values) => format!(
            "[{}]",
            values.iter().map(py_repr).collect::<Vec<_>>().join(", ")
        ),
        Value::Object(values) => format!(
            "{{{}}}",
            values
                .iter()
                .map(|(key, value)| format!(
                    "{}: {}",
                    py_repr(&Value::String(key.clone())),
                    py_repr(value)
                ))
                .collect::<Vec<_>>()
                .join(", ")
        ),
    }
}

fn py_repr(value: &Value) -> String {
    match value {
        Value::String(value) => python_string_repr(value),
        _ => py_string(value),
    }
}

fn python_string_repr(value: &str) -> String {
    let quote = if value.contains('\'') && !value.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut result = String::new();
    result.push(quote);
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
            character if character.is_control() && (character as u32) <= 0xff => {
                result.push_str(&format!("\\x{:02x}", character as u32));
            }
            character => result.push(character),
        }
    }
    result.push(quote);
    result
}

fn id_string(value: &Value) -> String {
    py_string(value)
}

fn python_is_digit(character: char) -> bool {
    let codepoint = character as u32;
    PYTHON_DIGIT_RANGES
        .iter()
        .any(|(start, end)| (*start..=*end).contains(&codepoint))
}

fn id_cmp(left: &str, right: &str) -> Ordering {
    let left_digits = !left.is_empty() && left.bytes().all(|byte| byte.is_ascii_digit());
    let right_digits = !right.is_empty() && right.bytes().all(|byte| byte.is_ascii_digit());
    match (left_digits, right_digits) {
        (true, true) => {
            let left_number = left.trim_start_matches('0');
            let right_number = right.trim_start_matches('0');
            let left_number = if left_number.is_empty() {
                "0"
            } else {
                left_number
            };
            let right_number = if right_number.is_empty() {
                "0"
            } else {
                right_number
            };
            left_number
                .len()
                .cmp(&right_number.len())
                .then_with(|| left_number.cmp(right_number))
        }
        (true, false) => Ordering::Less,
        (false, true) => Ordering::Greater,
        (false, false) => left.cmp(right),
    }
}

fn graph_data(graph: &Value) -> Result<&Map<String, Value>, ViewError> {
    let graph = data_object(graph)?;
    match graph.get("bundle").and_then(Value::as_object) {
        Some(bundle) => Ok(bundle),
        None => Ok(graph),
    }
}

pub fn graph_kind(graph: &Value) -> Result<&'static str, ViewError> {
    graph_kind_data(graph_data(graph)?)
}

fn graph_kind_data(graph: &Map<String, Value>) -> Result<&'static str, ViewError> {
    if graph.contains_key("investigation_id")
        || (graph.contains_key("schema_version") && graph.contains_key("events"))
    {
        Ok("research")
    } else if graph.contains_key("version") || graph.contains_key("nodes") {
        Ok("dev-memory")
    } else {
        Err(fail(
            "unrecognised graph: expected a dev-memory snapshot or a research graph bundle with nodes and edges",
        ))
    }
}

fn attrs(raw: &Map<String, Value>, reserved: &[&str]) -> Value {
    let mut output = raw
        .get("attrs")
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default();
    for (key, value) in raw {
        if !reserved.contains(&key.as_str()) && !output.contains_key(key) {
            output.insert(key.clone(), value.clone());
        }
    }
    Value::Object(output)
}

fn label(attrs: &Map<String, Value>, raw_type: &str, id: &str) -> String {
    for key in LABEL_FIELDS {
        if let Some(value) = attrs.get(*key) {
            match value {
                Value::String(value) if !value.trim().is_empty() => return value.trim().to_owned(),
                Value::Number(_) => return py_string(value),
                _ => {}
            }
        }
    }
    format!("{raw_type} {id}").trim().to_owned()
}

fn normalize_nodes(graph: &Map<String, Value>, aperture: &Value) -> Result<Vec<Node>, ViewError> {
    let empty = Value::Array(Vec::new());
    let raw_nodes = graph.get("nodes").unwrap_or(&empty);
    let nodes = raw_nodes
        .as_array()
        .ok_or_else(|| fail("graph.nodes must be a list"))?;
    let resolved = aperture["resolves"]["nodes"]
        .as_array()
        .map(|values| {
            values
                .iter()
                .filter_map(Value::as_str)
                .collect::<BTreeSet<_>>()
        })
        .unwrap_or_default();
    let mut seen = BTreeSet::new();
    let mut output = Vec::with_capacity(nodes.len());
    for (index, raw) in nodes.iter().enumerate() {
        let raw = raw
            .as_object()
            .ok_or_else(|| fail(format!("graph.nodes[{index}] must be an object")))?;
        let raw_id = raw.get("id");
        if raw_id.map_or(true, Value::is_null) {
            return Err(fail(format!("graph.nodes[{index}] has no id")));
        }
        let id = id_string(raw_id.unwrap());
        if id.trim().is_empty() {
            return Err(fail(format!("graph.nodes[{index}] has no id")));
        }
        if !seen.insert(id.clone()) {
            return Err(fail(format!("duplicate node id: {id}")));
        }
        let node_attrs = attrs(raw, RESERVED_NODE);
        let node_attrs = node_attrs
            .as_object()
            .expect("normalized attributes are an object");
        let raw_type = raw
            .get("type")
            .filter(|value| truthy(value))
            .map(id_string)
            .unwrap_or_else(|| UNRESOLVED.to_owned());
        let key = raw
            .get("key")
            .filter(|value| truthy(value))
            .map(id_string)
            .unwrap_or_else(|| id.clone());
        output.push(Node {
            id: id.clone(),
            display_type: if resolved.contains(raw_type.as_str()) {
                raw_type.clone()
            } else {
                UNRESOLVED.to_owned()
            },
            label: label(node_attrs, &raw_type, &id),
            raw_type,
            attrs: Value::Object(node_attrs.clone()),
            key,
        });
    }
    output.sort_by(|left, right| id_cmp(&left.id, &right.id));
    Ok(output)
}

fn canonical_json(value: &Value) -> String {
    match value {
        Value::Array(values) => format!(
            "[{}]",
            values
                .iter()
                .map(canonical_json)
                .collect::<Vec<_>>()
                .join(",")
        ),
        Value::Object(values) => {
            let mut keys = values.keys().collect::<Vec<_>>();
            keys.sort();
            let pairs = keys
                .into_iter()
                .map(|key| {
                    format!(
                        "{}:{}",
                        serde_json::to_string(key).unwrap_or_default(),
                        canonical_json(&values[key])
                    )
                })
                .collect::<Vec<_>>();
            format!("{{{}}}", pairs.join(","))
        }
        _ => serde_json::to_string(value).unwrap_or_default(),
    }
}

fn normalize_edges(
    graph: &Map<String, Value>,
    aperture: &Value,
    node_ids: &BTreeSet<String>,
) -> Result<(Vec<Edge>, usize), ViewError> {
    let empty = Value::Array(Vec::new());
    let raw_edges = graph.get("edges").unwrap_or(&empty);
    let edges = raw_edges
        .as_array()
        .ok_or_else(|| fail("graph.edges must be a list"))?;
    let resolved = aperture["resolves"]["edges"]
        .as_array()
        .map(|values| {
            values
                .iter()
                .filter_map(Value::as_str)
                .collect::<BTreeSet<_>>()
        })
        .unwrap_or_default();
    let mut dangling = 0;
    let mut prepared = Vec::<(String, String, String, String, Value)>::new();
    for (index, raw) in edges.iter().enumerate() {
        let raw = raw
            .as_object()
            .ok_or_else(|| fail(format!("graph.edges[{index}] must be an object")))?;
        let src = raw.get("src");
        let tgt = raw.get("tgt");
        if src.map_or(true, Value::is_null) || tgt.map_or(true, Value::is_null) {
            dangling += 1;
            continue;
        }
        let src = id_string(src.unwrap());
        let tgt = id_string(tgt.unwrap());
        if !node_ids.contains(&src) || !node_ids.contains(&tgt) {
            dangling += 1;
            continue;
        }
        let raw_type = raw
            .get("type")
            .filter(|value| truthy(value))
            .map(id_string)
            .unwrap_or_else(|| UNRESOLVED.to_owned());
        let base = match raw.get("id") {
            Some(Value::Null) | None => format!("e:{src}:{raw_type}:{tgt}"),
            Some(value) => id_string(value),
        };
        prepared.push((src, raw_type, tgt, base, attrs(raw, RESERVED_EDGE)));
    }
    prepared.sort_by(|left, right| {
        left.0
            .cmp(&right.0)
            .then_with(|| left.1.cmp(&right.1))
            .then_with(|| left.2.cmp(&right.2))
            .then_with(|| left.3.cmp(&right.3))
            .then_with(|| canonical_json(&left.4).cmp(&canonical_json(&right.4)))
    });
    let mut used = BTreeSet::new();
    let mut output = Vec::with_capacity(prepared.len());
    for (src, raw_type, tgt, base, edge_attrs) in prepared {
        let mut id = base.clone();
        let mut suffix = 2usize;
        while !used.insert(id.clone()) {
            id = format!("{base}#{suffix}");
            suffix += 1;
        }
        output.push(Edge {
            id,
            src,
            tgt,
            display_type: if resolved.contains(raw_type.as_str()) {
                raw_type.clone()
            } else {
                UNRESOLVED.to_owned()
            },
            raw_type,
            attrs: edge_attrs,
        });
    }
    output.sort_by(|left, right| id_cmp(&left.id, &right.id));
    Ok((output, dangling))
}

fn scope_graph(
    nodes: &[Node],
    edges: &[Edge],
    scope: &Value,
    depth: Option<usize>,
    scope_root: Option<&str>,
) -> Result<(Vec<Node>, BTreeSet<String>), ViewError> {
    let allowed_types = scope["node_types"]
        .as_array()
        .map(|values| {
            values
                .iter()
                .filter_map(Value::as_str)
                .collect::<BTreeSet<_>>()
        })
        .unwrap_or_default();
    let Some(root) = scope_root else {
        let selected = nodes
            .iter()
            .filter(|node| {
                allowed_types.is_empty() || allowed_types.contains(node.raw_type.as_str())
            })
            .cloned()
            .collect::<Vec<_>>();
        let ids = selected.iter().map(|node| node.id.clone()).collect();
        return Ok((selected, ids));
    };
    let root_node = nodes.iter().find(|node| node.id == root).ok_or_else(|| {
        fail(format!(
            "scope root {} is not in the graph",
            python_string_repr(root)
        ))
    })?;
    if !allowed_types.is_empty() && !allowed_types.contains(root_node.raw_type.as_str()) {
        return Err(fail(format!(
            "scope root {} is excluded by scope.node_types",
            python_string_repr(root)
        )));
    }
    let allowed_edges = scope["edge_types"]
        .as_array()
        .map(|values| {
            values
                .iter()
                .filter_map(Value::as_str)
                .collect::<BTreeSet<_>>()
        })
        .unwrap_or_default();
    let mut adjacency: BTreeMap<&str, BTreeSet<&str>> = nodes
        .iter()
        .map(|node| (node.id.as_str(), BTreeSet::new()))
        .collect();
    for edge in edges {
        if !allowed_edges.is_empty() && !allowed_edges.contains(edge.raw_type.as_str()) {
            continue;
        }
        adjacency.entry(&edge.src).or_default().insert(&edge.tgt);
        adjacency.entry(&edge.tgt).or_default().insert(&edge.src);
    }
    let limit = depth.unwrap_or(1);
    let mut reached = BTreeSet::from([root]);
    let mut frontier = BTreeSet::from([root]);
    for _ in 0..limit.min(nodes.len()) {
        frontier = frontier
            .iter()
            .flat_map(|id| adjacency.get(id).into_iter().flatten())
            .filter(|neighbor| !reached.contains(**neighbor))
            .copied()
            .collect();
        if frontier.is_empty() {
            break;
        }
        reached.extend(frontier.iter().copied());
    }
    let selected = nodes
        .iter()
        .filter(|node| {
            reached.contains(node.id.as_str())
                && (allowed_types.is_empty() || allowed_types.contains(node.raw_type.as_str()))
        })
        .cloned()
        .collect::<Vec<_>>();
    let ids = selected.iter().map(|node| node.id.clone()).collect();
    Ok((selected, ids))
}

fn count_degrees(edges: &[Edge]) -> BTreeMap<String, usize> {
    let mut degrees = BTreeMap::new();
    for edge in edges {
        *degrees.entry(edge.src.clone()).or_insert(0) += 1;
        *degrees.entry(edge.tgt.clone()).or_insert(0) += 1;
    }
    degrees
}

fn numeric_weight(value: Option<&Value>) -> Option<f64> {
    let value = value?;
    if value.is_boolean() {
        return None;
    }
    let number = value.as_number()?.as_f64()?;
    (number.is_finite() && number >= 0.0).then_some(number)
}

fn rounded_six(value: f64) -> f64 {
    let scaled = value * 1_000_000.0;
    let floor = scaled.floor();
    let fraction = scaled - floor;
    let rounded = if fraction < 0.5 {
        floor
    } else if fraction > 0.5 || (floor as i64) % 2 != 0 {
        floor + 1.0
    } else {
        floor
    };
    rounded / 1_000_000.0
}

fn group_for(
    raw_type: &str,
    display_type: &str,
    attrs: &Map<String, Value>,
    collapse: &Value,
) -> (String, bool) {
    if display_type == UNRESOLVED {
        return (
            collapse["unresolved"]
                .as_str()
                .unwrap_or(UNRESOLVED)
                .to_owned(),
            false,
        );
    }
    if let Some(attribute) = collapse["by_attr"][raw_type].as_str() {
        let value = attrs.get(attribute);
        if value.map_or(true, |value| {
            value.is_null() || py_string(value).trim().is_empty()
        }) {
            return (
                collapse["unresolved"]
                    .as_str()
                    .unwrap_or(UNRESOLVED)
                    .to_owned(),
                true,
            );
        }
        return (py_string(value.unwrap()).trim().to_owned(), true);
    }
    if let Some(group) = collapse["groups"][raw_type].as_str() {
        return (group.to_owned(), group != raw_type.to_lowercase());
    }
    (raw_type.to_lowercase(), false)
}

fn snapshot(graph: &Map<String, Value>, kind: &str, nodes: &[Node], root: Option<&str>) -> Value {
    let mut result = Map::from_iter([
        (
            "root".to_owned(),
            root.map(|value| Value::String(value.to_owned()))
                .unwrap_or(Value::Null),
        ),
        ("head".to_owned(), Value::Null),
        ("freshness".to_owned(), Value::Null),
        ("generated_at".to_owned(), Value::Null),
    ]);
    if let Some(repo) = nodes.iter().find(|node| node.raw_type == "Repo") {
        if let Some(attrs) = repo.attrs.as_object() {
            for key in ["root", "head", "freshness", "generated_at"] {
                if let Some(value) = attrs
                    .get(key)
                    .filter(|value| !value.is_null() && !py_string(value).trim().is_empty())
                {
                    result.insert(key.to_owned(), Value::String(py_string(value)));
                }
            }
        }
    } else if kind == "research" {
        if let Some(value) = graph.get("root").filter(|value| !value.is_null()) {
            result.insert("root".to_owned(), Value::String(py_string(value)));
        }
    }
    if let Some(value) = result.get("root").filter(|value| !value.is_null()) {
        result.insert("root".to_owned(), Value::String(py_string(value)));
    }
    Value::Object(result)
}

fn provenance(graph: &Map<String, Value>, kind: &str, source: Option<&str>) -> Value {
    let mut sources = BTreeSet::new();
    if let Some(values) = graph
        .get("provenance")
        .and_then(Value::as_object)
        .and_then(|values| values.get("sources"))
        .and_then(Value::as_array)
    {
        sources.extend(values.iter().map(py_string));
    }
    if let Some(source) = source.filter(|source| !source.is_empty()) {
        sources.insert(source.to_owned());
    }
    let mut result = Map::from_iter([
        (
            "sources".to_owned(),
            Value::Array(sources.into_iter().map(Value::String).collect()),
        ),
        ("derived".to_owned(), Value::Bool(true)),
        ("graph".to_owned(), Value::String(kind.to_owned())),
        (
            "graph_schema".to_owned(),
            graph
                .get("version")
                .or_else(|| graph.get("schema_version"))
                .cloned()
                .unwrap_or(Value::Null),
        ),
    ]);
    if let Some(investigation) = graph.get("investigation_id").filter(|value| truthy(value)) {
        result.insert(
            "investigation".to_owned(),
            Value::String(py_string(investigation)),
        );
    }
    Value::Object(result)
}

fn depth_value(value: Option<&Value>) -> Result<Option<usize>, ViewError> {
    let Some(value) = value else {
        return Ok(None);
    };
    if value.is_null() {
        return Ok(None);
    }
    let Some(number) = value.as_number() else {
        return Err(fail("depth must be an integer >= 0 or null"));
    };
    let raw = number.to_string();
    if raw.is_empty() || !raw.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(fail("depth must be an integer >= 0 or null"));
    }
    let depth = raw.parse::<usize>().unwrap_or(usize::MAX);
    Ok(Some(depth))
}

fn option_scope_root(value: Option<&Value>) -> Option<String> {
    value.filter(|value| !value.is_null()).map(id_string)
}

/// Build the deterministic view model from an explicit graph and aperture.
/// The aperture is validated here. This function performs no file or graph
/// source reads and does not resolve aperture names or repository overrides.
pub fn build_view(
    graph: &Value,
    aperture: &Value,
    options: &ViewOptions,
) -> Result<Value, ViewError> {
    let definition = validate_aperture(aperture).map_err(|error| fail(error.to_string()))?;
    let explicit_depth = depth_value(options.depth.as_ref())?;
    let data = graph_data(graph)?;
    let kind = graph_kind_data(data)?;
    let nodes = normalize_nodes(data, &definition)?;
    let all_node_ids = nodes
        .iter()
        .map(|node| node.id.clone())
        .collect::<BTreeSet<_>>();
    let (edges, dangling) = normalize_edges(data, &definition, &all_node_ids)?;

    let scope = &definition["scope"];
    let aperture_root = scope
        .get("root")
        .filter(|value| !value.is_null())
        .map(id_string);
    let override_root = option_scope_root(options.scope_root.as_ref());
    let effective_root = override_root.or(aperture_root);
    let effective_depth = explicit_depth.or_else(|| {
        scope
            .get("depth")
            .and_then(|value| depth_value(Some(value)).ok().flatten())
    });
    let (scoped_nodes, scoped_ids) = scope_graph(
        &nodes,
        &edges,
        scope,
        effective_depth,
        effective_root.as_deref(),
    )?;
    let allowed_edges = scope["edge_types"]
        .as_array()
        .map(|values| {
            values
                .iter()
                .filter_map(Value::as_str)
                .collect::<BTreeSet<_>>()
        })
        .unwrap_or_default();
    let scoped_edges = edges
        .iter()
        .filter(|edge| {
            scoped_ids.contains(&edge.src)
                && scoped_ids.contains(&edge.tgt)
                && (allowed_edges.is_empty() || allowed_edges.contains(edge.raw_type.as_str()))
        })
        .cloned()
        .collect::<Vec<_>>();
    let scope_node_omitted = nodes.len() - scoped_nodes.len();
    let scope_edge_omitted = edges.len() - scoped_edges.len();

    let degree = count_degrees(&scoped_edges);
    let truncate = definition["limits"]["truncate"]
        .as_str()
        .unwrap_or("degree");
    let mut priority = scoped_nodes.clone();
    if truncate == "id" {
        priority.sort_by(|left, right| id_cmp(&left.id, &right.id));
    } else {
        priority.sort_by(|left, right| {
            degree
                .get(&right.id)
                .copied()
                .unwrap_or(0)
                .cmp(&degree.get(&left.id).copied().unwrap_or(0))
                .then_with(|| id_cmp(&left.id, &right.id))
        });
    }
    let node_limit = definition["limits"]["max_nodes"]
        .as_u64()
        .unwrap_or(usize::MAX as u64) as usize;
    let kept_nodes = priority.into_iter().take(node_limit).collect::<Vec<_>>();
    let kept_ids = kept_nodes
        .iter()
        .map(|node| node.id.clone())
        .collect::<BTreeSet<_>>();
    let node_cap_omitted = scoped_nodes.len() - kept_nodes.len();
    let mut capped_edges = scoped_edges
        .iter()
        .filter(|edge| kept_ids.contains(&edge.src) && kept_ids.contains(&edge.tgt))
        .cloned()
        .collect::<Vec<_>>();
    let edge_endpoint_omitted = scoped_edges.len() - capped_edges.len();
    capped_edges.sort_by(|left, right| id_cmp(&left.id, &right.id));
    let edge_limit = definition["limits"]["max_edges"]
        .as_u64()
        .unwrap_or(usize::MAX as u64) as usize;
    let edge_cap_omitted = capped_edges.len().saturating_sub(edge_limit);
    capped_edges.truncate(edge_limit);
    let kept_edges = capped_edges;

    let final_degree = count_degrees(&kept_edges);
    let max_degree = final_degree.values().copied().max().unwrap_or(0);
    let mut output_nodes = Vec::with_capacity(kept_nodes.len());
    let mut group_counts = BTreeMap::<String, usize>::new();
    let mut group_collapsed = BTreeMap::<String, usize>::new();
    let mut ordered_kept_nodes = kept_nodes;
    ordered_kept_nodes.sort_by(|left, right| id_cmp(&left.id, &right.id));
    for node in ordered_kept_nodes {
        let attrs = node.attrs.as_object().expect("node attrs are an object");
        let (group, collapsed) = group_for(
            &node.raw_type,
            &node.display_type,
            attrs,
            &definition["collapse"],
        );
        *group_counts.entry(group.clone()).or_insert(0) += 1;
        if collapsed {
            *group_collapsed.entry(group.clone()).or_insert(0) += 1;
        }
        let weight = numeric_weight(attrs.get("weight")).unwrap_or_else(|| {
            if max_degree == 0 {
                0.0
            } else {
                final_degree.get(&node.id).copied().unwrap_or(0) as f64 / max_degree as f64
            }
        });
        output_nodes.push(Value::Object(Map::from_iter([
            ("id".to_owned(), Value::String(node.id)),
            ("type".to_owned(), Value::String(node.display_type)),
            ("raw_type".to_owned(), Value::String(node.raw_type)),
            ("label".to_owned(), Value::String(node.label)),
            ("group".to_owned(), Value::String(group)),
            ("attrs".to_owned(), node.attrs),
            (
                "weight".to_owned(),
                Number::from_f64(rounded_six(weight))
                    .map(Value::Number)
                    .unwrap_or(Value::Null),
            ),
            ("key".to_owned(), Value::String(node.key)),
        ])));
    }

    let output_edges = kept_edges
        .iter()
        .map(|edge| {
            Value::Object(Map::from_iter([
                ("id".to_owned(), Value::String(edge.id.clone())),
                ("src".to_owned(), Value::String(edge.src.clone())),
                ("tgt".to_owned(), Value::String(edge.tgt.clone())),
                ("type".to_owned(), Value::String(edge.display_type.clone())),
                ("raw_type".to_owned(), Value::String(edge.raw_type.clone())),
                ("attrs".to_owned(), edge.attrs.clone()),
            ]))
        })
        .collect::<Vec<_>>();
    let groups = group_counts
        .iter()
        .map(|(group, count)| {
            Value::Object(Map::from_iter([
                ("id".to_owned(), Value::String(group.clone())),
                (
                    "label".to_owned(),
                    definition["collapse"]["labels"]
                        .get(group)
                        .cloned()
                        .unwrap_or_else(|| Value::String(group.clone())),
                ),
                (
                    "count".to_owned(),
                    Value::Number(Number::from(*count as u64)),
                ),
                (
                    "collapsed".to_owned(),
                    Value::Number(Number::from(
                        group_collapsed.get(group).copied().unwrap_or(0) as u64,
                    )),
                ),
            ]))
        })
        .collect::<Vec<_>>();
    let colors = group_counts
        .keys()
        .enumerate()
        .map(|(index, group)| {
            (
                group.clone(),
                Value::String(PALETTE[index % PALETTE.len()].to_owned()),
            )
        })
        .collect::<Map<String, Value>>();

    let mut omitted_by = Map::new();
    for (key, value) in [
        ("scope_nodes", scope_node_omitted),
        ("scope_edges", scope_edge_omitted),
        ("node_cap", node_cap_omitted),
        ("edge_endpoints", edge_endpoint_omitted),
        ("edge_cap", edge_cap_omitted),
        ("dangling_edges", dangling),
    ] {
        if value > 0 {
            omitted_by.insert(key.to_owned(), Value::Number(Number::from(value as u64)));
        }
    }
    let omitted_nodes = scope_node_omitted + node_cap_omitted;
    let omitted_edges = scope_edge_omitted + edge_endpoint_omitted + edge_cap_omitted + dangling;
    let mut reasons = Vec::new();
    if scope_node_omitted > 0 || scope_edge_omitted > 0 {
        reasons.push("scope filter");
    }
    if node_cap_omitted > 0 || edge_endpoint_omitted > 0 {
        reasons.push("node cap");
    }
    if edge_cap_omitted > 0 {
        reasons.push("edge cap");
    }
    if dangling > 0 {
        reasons.push("dangling edges");
    }
    let omitted = Value::Object(Map::from_iter([
        (
            "nodes".to_owned(),
            Value::Number(Number::from(omitted_nodes as u64)),
        ),
        (
            "edges".to_owned(),
            Value::Number(Number::from(omitted_edges as u64)),
        ),
        (
            "reason".to_owned(),
            Value::String(if reasons.is_empty() {
                "none".to_owned()
            } else {
                reasons.join("; ")
            }),
        ),
        ("by".to_owned(), Value::Object(omitted_by)),
    ]));

    Ok(Value::Object(Map::from_iter([
        (
            "schema".to_owned(),
            Value::Number(Number::from(VIEW_SCHEMA)),
        ),
        ("aperture".to_owned(), definition["id"].clone()),
        (
            "snapshot".to_owned(),
            snapshot(data, kind, &nodes, options.root.as_deref()),
        ),
        ("nodes".to_owned(), Value::Array(output_nodes)),
        ("edges".to_owned(), Value::Array(output_edges)),
        ("groups".to_owned(), Value::Array(groups)),
        (
            "legend".to_owned(),
            Value::Object(Map::from_iter([
                ("color".to_owned(), Value::Object(colors)),
                (
                    "encoding".to_owned(),
                    definition["render"]["encoding"].clone(),
                ),
            ])),
        ),
        (
            "layout".to_owned(),
            Value::Object(Map::from_iter([
                ("kind".to_owned(), definition["render"]["layout"].clone()),
                ("seed".to_owned(), definition["render"]["seed"].clone()),
            ])),
        ),
        (
            "provenance".to_owned(),
            provenance(data, kind, options.source.as_deref()),
        ),
        ("omitted".to_owned(), omitted),
    ])))
}

/// Extract the first plausible date from each projected node for timeline
/// presentation. This is a pure presentation helper and makes no freshness or
/// chronology claim about the source value.
pub fn node_dates(nodes: &[Value]) -> Result<BTreeMap<String, String>, ViewError> {
    let mut output = BTreeMap::new();
    for (index, node) in nodes.iter().enumerate() {
        let node = node
            .as_object()
            .ok_or_else(|| fail(format!("nodes[{index}] must be an object")))?;
        let id = node
            .get("id")
            .ok_or_else(|| fail(format!("nodes[{index}] has no id")))?;
        let id = py_string(id);
        let attrs = match node.get("attrs") {
            Some(value) if truthy(value) => value
                .as_object()
                .ok_or_else(|| fail(format!("nodes[{index}].attrs must be an object")))?,
            _ => continue,
        };
        for field in DATE_FIELDS {
            let Some(value) = attrs.get(*field).filter(|value| !value.is_null()) else {
                continue;
            };
            let text = py_string(value);
            let characters = text.chars().collect::<Vec<_>>();
            if characters.len() >= 10 && characters[4] == '-' && characters[7] == '-' {
                output.insert(id.clone(), characters[..10].iter().collect());
                break;
            }
            if characters.len() == 8
                && characters
                    .iter()
                    .all(|character| python_is_digit(*character))
            {
                let date = format!(
                    "{}-{}-{}",
                    characters[..4].iter().collect::<String>(),
                    characters[4..6].iter().collect::<String>(),
                    characters[6..8].iter().collect::<String>()
                );
                output.insert(id.clone(), date);
                break;
            }
        }
    }
    Ok(output)
}

fn python_float(number: &Number) -> Result<String, ViewError> {
    let value = number
        .as_f64()
        .or_else(|| number.to_string().parse::<f64>().ok())
        .ok_or_else(|| fail("Out of range float values are not JSON compliant"))?;
    if !value.is_finite() {
        let rendered = if value.is_nan() {
            "NaN"
        } else if value.is_sign_positive() {
            "inf"
        } else {
            "-inf"
        };
        return Err(fail(format!(
            "Out of range float values are not JSON compliant: {rendered}"
        )));
    }
    let absolute = value.abs();
    let rust = if absolute != 0.0 && (absolute < 1e-4 || absolute >= 1e16) {
        format!("{value:e}")
    } else {
        Number::from_f64(value)
            .expect("JSON numbers are finite")
            .to_string()
    };
    let Some((mantissa, exponent)) = rust.split_once('e') else {
        return Ok(rust);
    };
    let exponent = exponent
        .parse::<i32>()
        .expect("Ryu emits a numeric exponent");
    Ok(if exponent < 0 {
        format!("{mantissa}e-{abs:02}", abs = exponent.unsigned_abs())
    } else {
        format!("{mantissa}e+{exponent:02}")
    })
}

fn indent(output: &mut String, depth: usize) {
    output.extend(std::iter::repeat(' ').take(depth * 2));
}

fn is_float_number(number: &Number) -> bool {
    number.is_f64()
        || number
            .to_string()
            .chars()
            .any(|character| matches!(character, '.' | 'e' | 'E'))
}

fn write_json(value: &Value, depth: usize, output: &mut String) -> Result<(), ViewError> {
    match value {
        Value::Null => output.push_str("null"),
        Value::Bool(value) => output.push_str(if *value { "true" } else { "false" }),
        Value::Number(number) if is_float_number(number) => output.push_str(&python_float(number)?),
        Value::Number(number) => output.push_str(&number.to_string()),
        Value::String(value) => {
            output.push_str(&serde_json::to_string(value).expect("JSON strings always serialize"))
        }
        Value::Array(values) if values.is_empty() => output.push_str("[]"),
        Value::Array(values) => {
            output.push_str("[\n");
            for (index, value) in values.iter().enumerate() {
                indent(output, depth + 1);
                write_json(value, depth + 1, output)?;
                if index + 1 < values.len() {
                    output.push(',');
                }
                output.push('\n');
            }
            indent(output, depth);
            output.push(']');
        }
        Value::Object(values) if values.is_empty() => output.push_str("{}"),
        Value::Object(values) => {
            let mut keys = values.keys().collect::<Vec<_>>();
            keys.sort();
            output.push_str("{\n");
            for (index, key) in keys.iter().enumerate() {
                indent(output, depth + 1);
                output.push_str(&serde_json::to_string(key).expect("JSON keys always serialize"));
                output.push_str(": ");
                write_json(&values[*key], depth + 1, output)?;
                if index + 1 < keys.len() {
                    output.push(',');
                }
                output.push('\n');
            }
            indent(output, depth);
            output.push('}');
        }
    }
    Ok(())
}

/// Serialize a report view with the Python runtime's sorted-key, two-space
/// JSON formatting and trailing newline. Input data is never modified.
pub fn render_json(view: &Value) -> Result<String, ViewError> {
    let mut output = String::new();
    write_json(view, 0, &mut output)?;
    output.push('\n');
    Ok(output)
}
