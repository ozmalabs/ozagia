use serde::{Deserialize, Serialize};
use serde_json::Value;

pub const VERSION: u32 = 1;

/// Versioned wire request. `validate` enforces each operation's exact shape.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub version: u32,
    pub op: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub source: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub start: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub end: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub at: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub text: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub python_tokenization: Option<bool>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct ContractError {
    pub code: &'static str,
    pub message: String,
}

impl Request {
    pub fn parse_json(input: &str) -> Result<Self, ContractError> {
        let request: Self = serde_json::from_str(input)
            .map_err(|_| invalid("request does not match the version 1 JSON shape"))?;
        request.validate()?;
        Ok(request)
    }

    pub fn validate(&self) -> Result<(), ContractError> {
        if self.version != VERSION {
            return Err(ContractError {
                code: "unsupported_version",
                message: "version must be 1".into(),
            });
        }
        let (required, allowed): (&[&str], &[&str]) = match self.op.as_str() {
            "from_lines" | "from_python" | "render" | "records" | "stats" => {
                (&["source"], &["source"])
            }
            "replace" => (
                &["source", "start", "end", "text"],
                &["source", "start", "end", "text"],
            ),
            "insert" => (&["source", "at", "text"], &["source", "at", "text"]),
            "delete" => (&["source", "start", "end"], &["source", "start", "end"]),
            "capabilities" => (&[], &["python_tokenization"]),
            _ => {
                return Err(ContractError {
                    code: "unknown_operation",
                    message: format!("unknown operation: {}", self.op),
                })
            }
        };
        let present = [
            ("source", self.source.is_some()),
            ("start", self.start.is_some()),
            ("end", self.end.is_some()),
            ("at", self.at.is_some()),
            ("text", self.text.is_some()),
            ("python_tokenization", self.python_tokenization.is_some()),
        ];
        for (field, is_present) in present {
            if is_present && !allowed.contains(&field) {
                return Err(invalid(format!(
                    "field {field} is not allowed for operation {}",
                    self.op
                )));
            }
        }
        for field in required {
            if !present
                .iter()
                .any(|(name, exists)| name == field && *exists)
            {
                return Err(invalid(format!(
                    "field {field} is required for operation {}",
                    self.op
                )));
            }
        }
        Ok(())
    }
}

fn invalid(message: impl Into<String>) -> ContractError {
    ContractError {
        code: "invalid_request",
        message: message.into(),
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Response {
    pub version: u32,
    pub ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub result: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<WireError>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct WireError {
    pub code: String,
    pub message: String,
}

impl Response {
    pub fn validate(&self) -> Result<(), ContractError> {
        if self.version != VERSION {
            return Err(invalid("response version must be 1"));
        }
        if (self.ok && (self.error.is_some() || self.result.is_none()))
            || (!self.ok && (self.error.is_none() || self.result.is_some()))
        {
            return Err(invalid(
                "response must contain result on success or error on failure",
            ));
        }
        Ok(())
    }
}

/// Typed success payload shape for capability discovery.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Capabilities {
    pub operations: Vec<String>,
    pub from_python: bool,
    pub offset_unit: String,
    pub offset_type: String,
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    #[test]
    fn shared_fixtures_round_trip_as_strict_json() {
        let cases: Value = serde_json::from_str(include_str!("../fixtures/cases.json")).unwrap();
        for case in cases.as_array().unwrap() {
            let input = case["request"].to_string();
            if case["name"] == "unknown field" {
                assert_eq!(
                    Request::parse_json(&input).unwrap_err().code,
                    "invalid_request"
                );
                let response: Response = serde_json::from_value(case["response"].clone()).unwrap();
                response.validate().unwrap();
                continue;
            }
            let request =
                Request::parse_json(&input).unwrap_or_else(|e| panic!("{}: {e:?}", case["name"]));
            assert_eq!(
                serde_json::to_value(request).unwrap(),
                case["request"],
                "{}",
                case["name"]
            );
            let response: Response = serde_json::from_value(case["response"].clone()).unwrap();
            response.validate().unwrap();
            assert_eq!(
                serde_json::to_value(response).unwrap(),
                case["response"],
                "{}",
                case["name"]
            );
        }
    }

    #[test]
    fn operation_shapes_are_strict() {
        for malformed in [
            r#"{"version":1,"op":"insert","source":"x","text":"y"}"#,
            r#"{"version":1,"op":"stats","source":"x","at":0}"#,
            r#"{"version":1,"op":"wat","source":"x"}"#,
        ] {
            assert!(Request::parse_json(malformed).is_err());
        }
    }
}
