use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;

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
    pub leaves: Option<Vec<Leaf>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub start: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub end: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub at: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub text: Option<String>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Leaf {
    pub kind: String,
    pub text: String,
}

#[derive(Clone, Debug, PartialEq)]
pub struct ContractError {
    pub code: &'static str,
    pub message: String,
}

impl Request {
    pub fn parse_json(input: &str) -> Result<Self, ContractError> {
        let value: Value = serde_json::from_str(input)
            .map_err(|_| invalid("request does not match the version 1 JSON shape"))?;
        let object = value
            .as_object()
            .ok_or_else(|| invalid("request must be a JSON object"))?;
        for field in [
            "version", "op", "source", "leaves", "start", "end", "at", "text",
        ] {
            if let Some(value) = object.get(field) {
                let valid = match field {
                    "version" => value.as_u64().is_some(),
                    "op" | "source" | "text" => value.as_str().is_some(),
                    "leaves" => value.is_array(),
                    "start" | "end" | "at" => value.as_i64().is_some(),
                    _ => unreachable!(),
                };
                if !valid {
                    return Err(invalid(format!("field {field} has the wrong JSON type")));
                }
            }
        }
        let request: Self = serde_json::from_value(value)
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
            "from_lines" | "from_python" | "render" | "cst_records" | "stats" => {
                (&["source"], &["source"])
            }
            "from_leaves" => (&["source", "leaves"], &["source", "leaves"]),
            "replace" => (
                &["source", "start", "end", "text"],
                &["source", "start", "end", "text"],
            ),
            "insert" => (&["source", "at", "text"], &["source", "at", "text"]),
            "delete" => (&["source", "start", "end"], &["source", "start", "end"]),
            "capabilities" => (&[], &[]),
            _ => {
                return Err(ContractError {
                    code: "unknown_operation",
                    message: format!("unknown operation: {}", self.op),
                })
            }
        };
        let present = [
            ("source", self.source.is_some()),
            ("leaves", self.leaves.is_some()),
            ("start", self.start.is_some()),
            ("end", self.end.is_some()),
            ("at", self.at.is_some()),
            ("text", self.text.is_some()),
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
    pub op: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub result: Option<ResultPayload>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<WireError>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(untagged)]
pub enum ResultPayload {
    Document(DocumentResult),
    Text(TextResult),
    Records(RecordsResult),
    Stats(StatsResult),
    Capabilities(Capabilities),
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct DocumentResult {
    pub text: String,
    pub leaves: Vec<Leaf>,
    pub stats: BTreeMap<String, i64>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct TextResult {
    pub text: String,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct RecordsResult {
    pub cst_records: Vec<CstRecord>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct CstRecord {
    pub kind: String,
    pub text: String,
    pub start: i64,
    pub end: i64,
    pub child_index: u64,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct StatsResult {
    pub stats: BTreeMap<String, i64>,
}

impl From<ContractError> for Response {
    fn from(error: ContractError) -> Self {
        Self {
            version: VERSION,
            ok: false,
            op: None,
            result: None,
            error: Some(WireError {
                code: error.code.to_owned(),
                message: error.message,
            }),
        }
    }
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
        if !self.ok {
            if let Some(op) = self.op.as_deref() {
                let known = [
                    "from_lines",
                    "from_leaves",
                    "from_python",
                    "render",
                    "replace",
                    "insert",
                    "delete",
                    "cst_records",
                    "stats",
                    "capabilities",
                ]
                .contains(&op);
                if !known
                    && self.error.as_ref().map(|error| error.code.as_str())
                        != Some("unknown_operation")
                {
                    return Err(invalid("error response operation is not recognized"));
                }
            }
        }
        if self.ok {
            let op = self
                .op
                .as_deref()
                .ok_or_else(|| invalid("successful response must identify its operation"))?;
            let matches = match op {
                "from_lines" | "from_leaves" | "from_python" | "replace" | "insert" | "delete" => {
                    matches!(self.result.as_ref(), Some(ResultPayload::Document(_)))
                }
                "render" => matches!(self.result.as_ref(), Some(ResultPayload::Text(_))),
                "cst_records" => matches!(self.result.as_ref(), Some(ResultPayload::Records(_))),
                "stats" => matches!(self.result.as_ref(), Some(ResultPayload::Stats(_))),
                "capabilities" => {
                    matches!(self.result.as_ref(), Some(ResultPayload::Capabilities(_)))
                }
                _ => false,
            };
            if !matches {
                return Err(invalid("result shape does not match response operation"));
            }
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
            if [
                "unknown field",
                "null field",
                "unsupported version",
                "unknown operation",
            ]
            .contains(&case["name"].as_str().unwrap())
            {
                let error = Request::parse_json(&input).unwrap_err();
                assert_eq!(error.code, case["response"]["error"]["code"]);
                assert_eq!(error.message, case["response"]["error"]["message"]);
                let response: Response = serde_json::from_value(case["response"].clone()).unwrap();
                response.validate().unwrap();
                assert_eq!(serde_json::to_value(response).unwrap(), case["response"]);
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
            let response_value = if case.get("python_response").is_some() {
                &case["python_response"]
            } else {
                &case["response"]
            };
            let response: Response = serde_json::from_value(response_value.clone()).unwrap();
            response.validate().unwrap();
            assert_eq!(
                response.op.as_deref(),
                case["request"]["op"].as_str(),
                "response operation must echo request operation: {}",
                case["name"]
            );
            if let Some(result) = &response.result {
                let op = case["request"]["op"].as_str().unwrap();
                let valid = match op {
                    "from_lines" | "from_leaves" | "from_python" | "replace" | "insert"
                    | "delete" => {
                        matches!(result, ResultPayload::Document(_))
                    }
                    "render" => matches!(result, ResultPayload::Text(_)),
                    "cst_records" => matches!(result, ResultPayload::Records(_)),
                    "stats" => matches!(result, ResultPayload::Stats(_)),
                    "capabilities" => matches!(result, ResultPayload::Capabilities(_)),
                    _ => false,
                };
                assert!(valid, "response type does not match operation {op}");
            }
            assert_eq!(
                serde_json::to_value(response).unwrap(),
                response_value.clone(),
                "{}",
                case["name"]
            );
            if case["name"] == "capabilities" {
                let capabilities: Capabilities =
                    serde_json::from_value(case["response"]["result"].clone()).unwrap();
                assert!(!capabilities.from_python);
            }
        }
    }

    #[test]
    fn operation_shapes_are_strict() {
        for malformed in [
            r#"{"version":1,"op":"insert","source":"x","text":"y"}"#,
            r#"{"version":1,"op":"stats","source":"x","at":0}"#,
            r#"{"version":1,"op":"capabilities","python_tokenization":false}"#,
            r#"{"version":1,"op":"capabilities","source":null}"#,
            r#"{"version":1,"op":"render","source":"x","text":null}"#,
            r#"{"version":1,"op":"wat","source":"x"}"#,
        ] {
            assert!(Request::parse_json(malformed).is_err());
        }
    }

    #[test]
    fn response_result_shapes_reject_unknown_fields() {
        let invalid = serde_json::json!({
            "version": 1,
            "ok": true,
            "result": {"text": "x", "unexpected": true}
        });
        assert!(serde_json::from_value::<Response>(invalid).is_err());
    }

    #[test]
    fn response_validation_binds_success_payload_to_operation() {
        let response = Response {
            version: VERSION,
            ok: true,
            op: Some("render".into()),
            result: Some(ResultPayload::Document(DocumentResult {
                text: "x".into(),
                leaves: vec![],
                stats: BTreeMap::new(),
            })),
            error: None,
        };
        assert_eq!(
            response.validate().unwrap_err().message,
            "result shape does not match response operation"
        );
    }

    #[test]
    fn error_response_rejects_unrecognized_operation_unless_error_is_unknown_operation() {
        let error = WireError {
            code: "invalid_request".into(),
            message: "bad".into(),
        };
        let response = Response {
            version: VERSION,
            ok: false,
            op: Some("invented".into()),
            result: None,
            error: Some(error.clone()),
        };
        assert!(response.validate().is_err());
        let unknown_operation = Response {
            error: Some(WireError {
                code: "unknown_operation".into(),
                message: "unknown".into(),
            }),
            ..response
        };
        assert!(unknown_operation.validate().is_ok());
    }
}
