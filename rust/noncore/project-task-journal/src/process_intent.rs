//! Effect-free projection of a small, explicit set of captured tool calls.
//!
//! Recognition records evidence about a requested operation. It does not
//! authorize or execute it. Unsupported and compound commands retain unknown
//! fields instead of inheriting meaning from prose or partial parsing.

use serde::{Deserialize, Serialize};
use serde_json::Value;

pub const PROCESS_INTENT_SCHEMA: &str = "ozagia.process-intent.v1";

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum Fact<T> {
    Known { value: T },
    Unknown { reason: String },
}

impl<T> Fact<T> {
    fn known(value: T) -> Self {
        Self::Known { value }
    }

    fn unknown(reason: &str) -> Self {
        Self::Unknown {
            reason: reason.to_owned(),
        }
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum CallKind {
    DocumentRead,
    TestExecution,
    Unknown,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct ProcessStep {
    pub executable: String,
    pub arguments: Vec<String>,
}

/// Facts about one captured request. The type has no permission or dispatch
/// field by design; a host must apply its own authorization separately.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct ProcessIntent {
    pub schema: String,
    pub call_id: String,
    pub workspace_digest: Fact<String>,
    pub kind: CallKind,
    pub intended_result: Fact<String>,
    pub inputs: Fact<Vec<String>>,
    pub pipeline: Fact<Vec<ProcessStep>>,
    pub interpreter: Fact<String>,
    pub outputs: Fact<Vec<String>>,
    pub side_effects: Fact<Vec<String>>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ProjectionError {
    InvalidCallId,
}

impl std::fmt::Display for ProjectionError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::InvalidCallId => f.write_str("captured tool call ID is invalid"),
        }
    }
}

impl std::error::Error for ProjectionError {}

/// Project only a captured call's explicit name and arguments. Tool
/// descriptions, assistant prose, and prior outputs are never consulted.
pub fn project_call(
    call_id: &str,
    workspace_digest: Option<&str>,
    tool_name: &str,
    arguments: &Value,
) -> Result<ProcessIntent, ProjectionError> {
    if call_id.is_empty() || call_id.chars().any(char::is_control) {
        return Err(ProjectionError::InvalidCallId);
    }

    let workspace_digest = workspace_digest
        .filter(|digest| !digest.is_empty() && !digest.chars().any(char::is_control))
        .map(|digest| Fact::known(digest.to_owned()))
        .unwrap_or_else(|| Fact::unknown("workspace digest is not attached to this call"));

    let mut result = ProcessIntent {
        schema: PROCESS_INTENT_SCHEMA.to_owned(),
        call_id: call_id.to_owned(),
        workspace_digest,
        kind: CallKind::Unknown,
        intended_result: Fact::unknown("operation shape is unsupported"),
        inputs: Fact::unknown("input facts are unavailable"),
        pipeline: Fact::unknown("pipeline shape is unsupported"),
        interpreter: Fact::unknown("interpreter is unverified"),
        outputs: Fact::unknown("outputs require a structured receipt"),
        side_effects: Fact::unknown("side effects are unassessed"),
    };

    if matches!(tool_name, "Read" | "read_file" | "read_files") {
        result.kind = CallKind::DocumentRead;
        result.intended_result = Fact::known("read the selected document".to_owned());
        result.inputs = arguments
            .get("file_path")
            .or_else(|| arguments.get("path"))
            .and_then(Value::as_str)
            .map(|path| Fact::known(vec![path.to_owned()]))
            .unwrap_or_else(|| Fact::unknown("document path is missing or not a string"));
        result.pipeline = Fact::known(Vec::new());
        result.interpreter = Fact::known("host document reader".to_owned());
        result.side_effects = Fact::known(Vec::new());
        return Ok(result);
    }

    if tool_name == "run_tests" {
        result.kind = CallKind::TestExecution;
        result.intended_result = Fact::known("run the requested test suite".to_owned());
        result.inputs = Fact::unknown("suite and workspace are confirmed by the receipt");
        result.interpreter = Fact::unknown("runner identity requires the structured receipt");
        result.side_effects = Fact::unknown("test code may modify the workspace");
        return Ok(result);
    }

    if !matches!(tool_name, "Bash" | "execute_bash" | "shell") {
        return Ok(result);
    }
    let Some(command) = arguments.get("command").and_then(Value::as_str) else {
        return Ok(result);
    };
    let Some(words) = direct_words(command) else {
        return Ok(result);
    };
    let Some((executable, arguments, interpreter)) = pytest_invocation(&words) else {
        return Ok(result);
    };

    result.kind = CallKind::TestExecution;
    result.intended_result = Fact::known("run pytest".to_owned());
    result.inputs = Fact::known(
        arguments
            .iter()
            .filter(|word| !word.starts_with('-'))
            .cloned()
            .collect(),
    );
    result.pipeline = Fact::known(vec![ProcessStep {
        executable: executable.to_owned(),
        arguments,
    }]);
    result.interpreter = interpreter
        .map(|name| Fact::known(name.to_owned()))
        .unwrap_or_else(|| Fact::unknown("pytest entrypoint interpreter is not captured"));
    result.side_effects = Fact::unknown("test code may modify the workspace");
    Ok(result)
}

fn direct_words(command: &str) -> Option<Vec<String>> {
    let trimmed = command.trim();
    if trimmed.is_empty()
        || !trimmed
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || b"_./ -".contains(&byte))
    {
        return None;
    }
    let words: Vec<_> = trimmed
        .split(' ')
        .filter(|word| !word.is_empty())
        .map(str::to_owned)
        .collect();
    (!words.is_empty()).then_some(words)
}

fn pytest_invocation(words: &[String]) -> Option<(&str, Vec<String>, Option<&str>)> {
    let (executable, arguments, interpreter) = match words {
        [python, flag, module, rest @ ..]
            if matches!(python.as_str(), "python" | "python3")
                && flag == "-m"
                && module == "pytest" =>
        {
            ("pytest", rest.to_vec(), Some(python.as_str()))
        }
        [executable, rest @ ..] if executable == "pytest" => ("pytest", rest.to_vec(), None),
        _ => return None,
    };
    if arguments
        .iter()
        .all(|word| matches!(word.as_str(), "-q" | "-v" | "-x") || !word.starts_with('-'))
    {
        Some((executable, arguments, interpreter))
    } else {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn known<T: for<'de> Deserialize<'de>>(value: &Fact<T>) -> Option<&T> {
        match value {
            Fact::Known { value } => Some(value),
            Fact::Unknown { .. } => None,
        }
    }

    #[test]
    fn direct_pytest_call_preserves_shape_without_granting_authority() {
        let intent = project_call(
            "call-1",
            Some("sha256:workspace"),
            "Bash",
            &json!({"command":"python3 -m pytest -q tests/unit.py", "description":"approved command"}),
        )
        .unwrap();
        assert_eq!(intent.kind, CallKind::TestExecution);
        assert_eq!(intent.call_id, "call-1");
        assert_eq!(
            known(&intent.pipeline),
            Some(&vec![ProcessStep {
                executable: "pytest".into(),
                arguments: vec!["-q".into(), "tests/unit.py".into()],
            }])
        );
        assert_eq!(
            known(&intent.interpreter).map(String::as_str),
            Some("python3")
        );
        assert!(matches!(intent.outputs, Fact::Unknown { .. }));
        assert!(matches!(intent.side_effects, Fact::Unknown { .. }));
        let encoded = serde_json::to_value(intent).unwrap();
        assert!(encoded.get("permission").is_none());
        assert!(encoded.get("dispatch").is_none());
    }

    #[test]
    fn document_read_and_saved_report_text_have_distinct_provenance() {
        let read = project_call(
            "read-1",
            None,
            "Read",
            &json!({"file_path":"reports/tests.txt"}),
        )
        .unwrap();
        assert_eq!(read.kind, CallKind::DocumentRead);
        assert_eq!(
            known(&read.inputs),
            Some(&vec!["reports/tests.txt".to_owned()])
        );

        let shell = project_call(
            "shell-1",
            None,
            "Bash",
            &json!({"command":"cat reports/tests.txt", "description":"12 tests passed"}),
        )
        .unwrap();
        assert_eq!(shell.kind, CallKind::Unknown);
    }

    #[test]
    fn compound_inline_and_unsupported_shell_inputs_remain_unknown() {
        for command in [
            "pytest -q; echo done",
            "pytest -q | tail -5",
            "python3 -c \"print('pytest')\"",
            "pytest${suffix}",
            "python3 -m pytest --rootdir tests",
        ] {
            let intent = project_call("call", None, "shell", &json!({"command": command})).unwrap();
            assert_eq!(intent.kind, CallKind::Unknown, "{command}");
            assert!(matches!(intent.pipeline, Fact::Unknown { .. }), "{command}");
        }
    }

    #[test]
    fn run_tests_does_not_claim_suite_or_runner_without_receipt() {
        let intent = project_call("run-1", None, "run_tests", &json!({})).unwrap();
        assert_eq!(intent.kind, CallKind::TestExecution);
        assert!(matches!(intent.inputs, Fact::Unknown { .. }));
        assert!(matches!(intent.interpreter, Fact::Unknown { .. }));
        assert!(matches!(intent.outputs, Fact::Unknown { .. }));
    }

    #[test]
    fn invalid_call_ids_fail_closed() {
        assert_eq!(
            project_call("bad\ncall", None, "Read", &json!({})).unwrap_err(),
            ProjectionError::InvalidCallId
        );
        assert_eq!(
            project_call("", None, "Read", &json!({})).unwrap_err(),
            ProjectionError::InvalidCallId
        );
    }

    #[test]
    fn shared_python_oracle_cases_match_rust_classification() {
        #[derive(Deserialize)]
        struct Fixture {
            schema: String,
            cases: Vec<Case>,
        }
        #[derive(Deserialize)]
        struct Case {
            id: String,
            tool_name: String,
            arguments: Value,
            expected: String,
        }

        let fixture: Fixture =
            serde_json::from_str(include_str!("../fixtures/process-intent.v1.json")).unwrap();
        assert_eq!(fixture.schema, PROCESS_INTENT_SCHEMA);
        for case in fixture.cases {
            let projected =
                project_call("fixture-call", None, &case.tool_name, &case.arguments).unwrap();
            let actual = serde_json::to_value(projected.kind)
                .unwrap()
                .as_str()
                .unwrap()
                .to_owned();
            assert_eq!(actual, case.expected, "{}", case.id);
        }
    }
}
