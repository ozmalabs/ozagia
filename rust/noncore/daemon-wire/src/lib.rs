//! Pure framing and opaque-envelope helpers for daemon protocol v1.
use serde_json::{Map, Value};
use std::fmt;

pub const PROTOCOL_VERSION: u64 = 1;
pub const MAX_MESSAGE_BYTES: usize = 16 * 1024 * 1024;

/// Return whether a `tool` or `after` request is expired before dispatch.
/// `now_ms` is Unix epoch milliseconds. Integer deadlines retain exact
/// comparison even beyond `f64`'s integer precision; fractional deadlines use
/// Python-compatible `f64` comparison. Expiry stays strict (`now > deadline`)
/// and applies before dispatch only.
pub fn request_expired(request: &Value, now_ms: f64) -> bool {
    let Some(object) = request.as_object() else {
        return false;
    };
    if !matches!(
        object.get("op").and_then(Value::as_str),
        Some("tool" | "after")
    ) {
        return false;
    }
    let Some(deadline) = object.get("deadline_ms").and_then(Value::as_number) else {
        return false;
    };
    deadline_expired(deadline, now_ms)
}

fn greater_than_i64(now_ms: f64, deadline_ms: i64) -> bool {
    if now_ms.is_nan() {
        return false;
    }
    const I64_UPPER_EXCLUSIVE: f64 = 9_223_372_036_854_775_808.0;
    const I64_LOWER_INCLUSIVE: f64 = -9_223_372_036_854_775_808.0;
    if now_ms >= I64_UPPER_EXCLUSIVE {
        return true;
    }
    if now_ms < I64_LOWER_INCLUSIVE {
        return false;
    }
    let whole = now_ms as i64;
    whole > deadline_ms || (whole == deadline_ms && now_ms.fract() > 0.0)
}

fn greater_than_u64(now_ms: f64, deadline_ms: u64) -> bool {
    if now_ms.is_nan() || now_ms < 0.0 {
        return false;
    }
    const U64_UPPER_EXCLUSIVE: f64 = 18_446_744_073_709_551_616.0;
    if now_ms >= U64_UPPER_EXCLUSIVE {
        return true;
    }
    let whole = now_ms as u64;
    whole > deadline_ms || (whole == deadline_ms && now_ms.fract() > 0.0)
}

fn compare_integer_text(now_ms: f64, deadline: &str) -> bool {
    if now_ms.is_nan() || now_ms == f64::NEG_INFINITY {
        return false;
    }
    if now_ms == f64::INFINITY {
        return true;
    }
    const U64_UPPER_EXCLUSIVE: f64 = 18_446_744_073_709_551_616.0;
    const I64_LOWER_INCLUSIVE: f64 = -9_223_372_036_854_775_808.0;
    if now_ms >= I64_LOWER_INCLUSIVE && now_ms < U64_UPPER_EXCLUSIVE {
        return deadline.starts_with('-');
    }

    let now_integer = format!("{now_ms:.0}");
    let (now_negative, now_digits) = split_integer(&now_integer);
    let (deadline_negative, deadline_digits) = split_integer(deadline);
    match now_negative.cmp(&deadline_negative) {
        std::cmp::Ordering::Less => true,
        std::cmp::Ordering::Greater => false,
        std::cmp::Ordering::Equal => {
            let magnitude_order = now_digits
                .len()
                .cmp(&deadline_digits.len())
                .then_with(|| now_digits.cmp(deadline_digits));
            if now_negative {
                magnitude_order == std::cmp::Ordering::Less
            } else {
                magnitude_order == std::cmp::Ordering::Greater
            }
        }
    }
}

fn split_integer(value: &str) -> (bool, &str) {
    value
        .strip_prefix('-')
        .map_or((false, value), |digits| (true, digits))
}

fn deadline_expired(deadline: &serde_json::Number, now_ms: f64) -> bool {
    if let Some(integer) = deadline.as_i64() {
        return greater_than_i64(now_ms, integer);
    }
    if let Some(integer) = deadline.as_u64() {
        return greater_than_u64(now_ms, integer);
    }
    let text = deadline.to_string();
    if !text.contains(['.', 'e', 'E']) {
        return compare_integer_text(now_ms, &text);
    }
    deadline
        .as_f64()
        .is_some_and(|deadline_ms| now_ms > deadline_ms)
}

#[derive(Clone, Debug, PartialEq)]
pub enum Frame {
    Blank,
    Json(Value),
    Error { id: Value, error: String },
    Oversized,
}

#[derive(Debug)]
pub enum EncodeError {
    Json(serde_json::Error),
    Oversized { bytes: usize },
}

impl fmt::Display for EncodeError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Json(error) => write!(f, "JSON encoding failed: {error}"),
            Self::Oversized { bytes } => {
                write!(
                    f,
                    "encoded frame is {bytes} bytes; limit is {MAX_MESSAGE_BYTES}"
                )
            }
        }
    }
}

impl std::error::Error for EncodeError {}

impl From<serde_json::Error> for EncodeError {
    fn from(error: serde_json::Error) -> Self {
        Self::Json(error)
    }
}

/// Decode a complete frame, counting every byte including its newline.
/// Error strings mirror the server's established envelope wording. JSON
/// parser detail follows serde_json and can differ from CPython diagnostics.
pub fn decode_frame(bytes: &[u8]) -> Frame {
    if bytes.len() > MAX_MESSAGE_BYTES {
        return Frame::Oversized;
    }
    if bytes.iter().all(u8::is_ascii_whitespace) {
        return Frame::Blank;
    }
    let text = match std::str::from_utf8(bytes) {
        Ok(text) => text,
        Err(error) => {
            return Frame::Error {
                id: Value::Null,
                error: format!("bad JSON: {error}"),
            }
        }
    };
    match serde_json::from_str::<Value>(text) {
        Ok(value) if value.is_object() => Frame::Json(value),
        Ok(_) => Frame::Error {
            id: Value::Null,
            error: "a request must be a JSON object".to_owned(),
        },
        Err(error) => Frame::Error {
            id: Value::Null,
            error: format!("bad JSON: {error}"),
        },
    }
}

/// Encode a JSON envelope as UTF-8 JSON followed by exactly one newline.
pub fn encode_frame(value: &Value) -> Result<Vec<u8>, EncodeError> {
    let mut bytes = serde_json::to_vec(value)?;
    bytes.push(b'\n');
    if bytes.len() > MAX_MESSAGE_BYTES {
        return Err(EncodeError::Oversized { bytes: bytes.len() });
    }
    Ok(bytes)
}

/// Construct the established invalid-request envelope.
pub fn error_envelope(id: Value, error: impl Into<String>) -> Value {
    let mut map = Map::new();
    map.insert("id".into(), id);
    map.insert("ok".into(), Value::Bool(false));
    map.insert("error".into(), Value::String(error.into()));
    Value::Object(map)
}

/// Python client compatibility: a missing reply ID is accepted; a present
/// non-null ID must equal the request ID.
pub fn reply_id_matches(request_id: &Value, reply: &Value) -> bool {
    reply
        .as_object()
        .and_then(|object| object.get("id"))
        .map_or(true, |reply_id| {
            reply_id.is_null() || reply_id == request_id
        })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frame_limit_includes_newline() {
        let mut exact = vec![b' '; MAX_MESSAGE_BYTES - 1];
        exact.push(b'\n');
        assert_eq!(decode_frame(&exact), Frame::Blank);
        exact.push(b' ');
        assert_eq!(decode_frame(&exact), Frame::Oversized);
    }

    #[test]
    fn opaque_envelopes_and_ids() {
        let request = br#"{"id":17,"op":"future","extra":{"x":[1,true,null]},"large_integer":18446744073709551617}"#;
        let Frame::Json(value) = decode_frame(request) else {
            panic!("request")
        };
        assert_eq!(value["op"], "future");
        assert_eq!(value["extra"]["x"][2], Value::Null);
        assert_eq!(value["large_integer"].to_string(), "18446744073709551617");
        let reply = serde_json::json!({"id":17,"ok":true,"new_field":{"x":1}});
        assert!(reply_id_matches(&Value::from(17), &reply));
        assert!(reply_id_matches(
            &Value::from(17),
            &serde_json::json!({"ok":true})
        ));
        assert!(!reply_id_matches(
            &Value::from(17),
            &serde_json::json!({"id":18})
        ));
    }

    #[test]
    fn invalid_and_blank_frames() {
        assert_eq!(decode_frame(b" \t\r\n"), Frame::Blank);
        assert!(matches!(decode_frame(b"[1]\n"), Frame::Error { error, .. }
            if error == "a request must be a JSON object"));
        assert!(
            matches!(decode_frame(&[255, b'\n']), Frame::Error { error, .. }
            if error.starts_with("bad JSON:"))
        );
        assert!(
            matches!(decode_frame(b"not json\n"), Frame::Error { error, .. }
            if error.starts_with("bad JSON:"))
        );
    }

    #[test]
    fn encode_is_newline_delimited() {
        let bytes = encode_frame(&serde_json::json!({"ok": true})).unwrap();
        assert_eq!(bytes.last(), Some(&b'\n'));
        assert_eq!(serde_json::from_slice::<Value>(&bytes).unwrap()["ok"], true);
    }

    #[test]
    fn encode_enforces_complete_frame_byte_limit() {
        let exact = Value::String("x".repeat(MAX_MESSAGE_BYTES - 3));
        let bytes = encode_frame(&exact).unwrap();
        assert_eq!(bytes.len(), MAX_MESSAGE_BYTES);
        assert_eq!(bytes.last(), Some(&b'\n'));

        let over = Value::String("x".repeat(MAX_MESSAGE_BYTES - 2));
        assert!(matches!(
            encode_frame(&over),
            Err(EncodeError::Oversized { bytes }) if bytes == MAX_MESSAGE_BYTES + 1
        ));
    }

    #[test]
    fn deadline_shared_fixtures() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/deadlines.json")).unwrap();
        for case in fixture["cases"].as_array().unwrap() {
            let request = &case["request"];
            let now_ms = case["now_ms"].as_f64().unwrap();
            assert_eq!(
                request_expired(request, now_ms),
                case["expired"].as_bool().unwrap(),
                "{}",
                case["name"].as_str().unwrap()
            );
        }
    }

    #[test]
    fn shared_fixture_cases() {
        let fixture: Value = serde_json::from_str(include_str!("../fixtures/cases.json")).unwrap();
        assert_eq!(fixture["max_frame_bytes"], MAX_MESSAGE_BYTES);
        for case in fixture["cases"].as_array().unwrap() {
            let name = case["name"].as_str().unwrap();
            let frame = if let Some(bytes) = case.get("bytes") {
                bytes
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|byte| byte.as_u64().unwrap() as u8)
                    .collect()
            } else {
                case.get("wire")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .as_bytes()
                    .to_vec()
            };
            match case["kind"].as_str().unwrap() {
                "request" | "response" => {
                    let decoded = if case.get("cap_test").is_some() {
                        let mut exact = br#"{"id":1,"op":"x"}"#.to_vec();
                        exact.resize(MAX_MESSAGE_BYTES - 1, b' ');
                        exact.push(b'\n');
                        decode_frame(&exact)
                    } else {
                        decode_frame(&frame)
                    };
                    let Frame::Json(decoded) = decoded else {
                        panic!("{name}: {decoded:?}")
                    };
                    if let Some(integer) = case.get("large_integer") {
                        assert_eq!(
                            decoded["large_integer"].to_string(),
                            integer.to_string(),
                            "{name}"
                        );
                    }
                }
                "blank" => assert_eq!(decode_frame(&frame), Frame::Blank, "{name}"),
                "error" => assert!(
                    matches!(decode_frame(&frame), Frame::Error { .. }),
                    "{name}"
                ),
                "oversized" => assert_eq!(
                    decode_frame(&vec![b' '; MAX_MESSAGE_BYTES + 1]),
                    Frame::Oversized,
                    "{name}"
                ),
                other => panic!("unknown fixture kind {other}"),
            }
        }
        for case in fixture["reply_ids"].as_array().unwrap() {
            let request_id = &case["request_id"];
            let reply = if case["reply_id"].is_null() && case["name"] == "missing" {
                serde_json::json!({})
            } else {
                serde_json::json!({"id": case["reply_id"]})
            };
            assert_eq!(
                reply_id_matches(request_id, &reply),
                case["accepted"],
                "{}",
                case["name"]
            );
        }
    }
}
