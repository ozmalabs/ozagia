use ozagia_portfolio_admission::{prepare_scheduled_claim, Approval, SourceRevisions};
use serde::{Deserialize, Serialize};
use std::io::{self, Read, Write};

const MAX_INPUT_BYTES: u64 = 20 * 1024 * 1024;

#[derive(Deserialize)]
struct Input {
    graph_json: String,
    current_snapshot_digest: String,
    current_source_revisions: SourceRevisions,
    approval: Approval,
    schedule_inputs: ozagia_portfolio_queue::ScheduleInputs,
}

#[derive(Serialize)]
struct Output {
    schema: &'static str,
    graph_artifact_digest: String,
    capability: ozagia_portfolio_admission::ClaimCapability,
    /// Caller-supplied assertions and evidence references, not authenticated authority.
    unverified_approval_envelope: Approval,
    event: serde_json::Value,
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut bytes = Vec::new();
    io::stdin()
        .take(MAX_INPUT_BYTES + 1)
        .read_to_end(&mut bytes)?;
    if bytes.len() as u64 > MAX_INPUT_BYTES {
        return Err("admission input exceeds 20 MiB".into());
    }
    let input: Input = serde_json::from_slice(&bytes)?;
    let prepared = prepare_scheduled_claim(
        &input.graph_json,
        &input.current_snapshot_digest,
        &input.current_source_revisions,
        &input.approval,
        input.schedule_inputs,
    )
    .map_err(|error| format!("admission refused: {error:?}"))?;
    let event_json = prepared
        .claim
        .qualified_claim_event_json()
        .map_err(|error| format!("cannot encode B2 event: {error:?}"))?;
    let event: serde_json::Value = serde_json::from_str(&event_json)?;
    let output = Output {
        schema: "ozagia.portfolio-admission.v1",
        graph_artifact_digest: prepared.capability.graph_artifact_digest.clone(),
        capability: prepared.capability,
        unverified_approval_envelope: input.approval,
        event,
    };
    serde_json::to_writer_pretty(io::stdout().lock(), &output)?;
    io::stdout().lock().write_all(b"\n")?;
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("ozagia-portfolio-admission: {error}");
        std::process::exit(2);
    }
}
