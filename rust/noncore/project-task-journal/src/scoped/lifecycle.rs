//! Typed offline outcomes. No command, workspace or signer access.
use super::{Approval, Error, Event, JournalError, Signature, VerifyingKey};
use crate::{route_evidence::SCHEMA, State};
use serde_json::json;
use sha2::{Digest, Sha256};

pub enum Step {
    Claim,
    Decision,
    Start {
        base: [u8; 32],
    },
    Reconciled {
        workspace: [u8; 32],
    },
    Verdict {
        workspace: [u8; 32],
        rubric: [u8; 32],
        passed: bool,
        signature: [u8; 64],
    },
    Commit {
        workspace: [u8; 32],
        verdict_receipt: String,
    },
}

fn hash(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}
fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|x| format!("{x:02x}")).collect()
}

/// The independent verifier reads the actual first event from B2, checks
/// the product and signs these exact bytes outside this crate.
pub fn verdict_bytes(
    claim: &Event,
    workspace: &[u8; 32],
    rubric: &[u8; 32],
    passed: bool,
) -> Result<Vec<u8>, Error> {
    serde_json::to_vec(&(
        "ozagia.offline-verdict.v1",
        claim,
        workspace,
        rubric,
        passed,
    ))
    .map_err(|_| Error::InvalidAddress)
}

pub(crate) fn transition(
    claim: &Event,
    request: &Approval,
    step: &Step,
    verifier: &[u8; 32],
) -> Result<Event, Error> {
    let Event::QualifiedClaim {
        task,
        revision,
        generation,
        admission: Some(a),
        ..
    } = claim
    else {
        return Err(Error::InvalidAddress);
    };
    if matches!(step, Step::Claim) {
        return Ok(claim.clone());
    }
    let scope = a
        .authority_scope_sha256
        .as_ref()
        .ok_or(Error::InvalidAddress)?;
    let attempt = request
        .attempt_id
        .as_ref()
        .filter(|s| !s.trim().is_empty())
        .ok_or(Error::InvalidAddress)?;
    let (kind, data) = match step {
        Step::Claim => unreachable!(),
        Step::Decision => (
            "decision",
            json!({"route":{"id":request.role_route_id},"graph_snapshot":request.snapshot_digest,"policy":scope,"estimator":"offline","exclusions":[],"predictions":[],"probability":null}),
        ),
        Step::Start { base } => ("start", json!({"workspace":hex(base)})),
        Step::Reconciled { workspace } => (
            "finish",
            json!({"status":"completed","workspace":hex(workspace),"failure":null,"intervention":null,"measurements":{},"evidence":[hex(workspace)]}),
        ),
        Step::Verdict {
            workspace,
            rubric,
            passed,
            signature,
        } => {
            let deny = || Error::InvalidApproval("independent verdict required");
            VerifyingKey::from_bytes(verifier)
                .map_err(|_| deny())?
                .verify_strict(
                    &verdict_bytes(claim, workspace, rubric, *passed)?,
                    &Signature::from_bytes(signature),
                )
                .map_err(|_| deny())?;
            (
                "verdict",
                json!({"workspace":hex(workspace),"rubric":hex(rubric),"result":if *passed{"accepted"}else{"rejected"},"dimensions":{"verified":passed},"evidence":[hex(signature)],"supersedes":null}),
            )
        }
        Step::Commit {
            workspace,
            verdict_receipt,
        } => {
            return Ok(Event::Commit {
                task: task.clone(),
                revision: *revision,
                generation: *generation,
                idempotency: format!("{scope}:commit:{}", hex(workspace)),
                receipt: verdict_receipt.clone(),
            })
        }
    };
    let id = format!("{scope}:{kind}");
    let mut evidence = json!({"schema":SCHEMA,"scope":scope,"id":id,"kind":kind,"task_revision":request.snapshot_digest,"attempt":attempt,"phase":request.phase,"route_id":request.role_route_id,"data":data});
    if kind == "finish" {
        evidence["recipient_effect"] = json!("observed");
        evidence["recipient_effect_evidence"] = evidence["data"]["evidence"].clone();
    }
    let receipt = hash(&serde_json::to_vec(&evidence).map_err(|_| Error::InvalidAddress)?);
    Ok(Event::RouteOutcomeEvidence {
        task: task.clone(),
        revision: *revision,
        attempt_id: attempt.clone(),
        phase: request.phase.clone(),
        scope: scope.clone(),
        event_id: id,
        evidence,
        receipt,
    })
}

fn decode<const N: usize>(value: &serde_json::Value) -> Result<[u8; N], JournalError> {
    let text = value
        .as_str()
        .filter(|s| s.is_ascii() && s.len() == 2 * N)
        .ok_or(JournalError::Fenced)?;
    let mut out = [0; N];
    for (i, b) in out.iter_mut().enumerate() {
        *b = u8::from_str_radix(&text[2 * i..2 * i + 2], 16).map_err(|_| JournalError::Fenced)?;
    }
    Ok(out)
}

fn confirm_verdict(
    claim: &Event,
    verdict: &serde_json::Value,
    receipt: &str,
    policy: &super::policy::Policy,
    passed: bool,
) -> Result<(), JournalError> {
    if decode::<32>(&verdict["data"]["rubric"])? != policy.rubric
        || hash(&serde_json::to_vec(verdict).map_err(|_| JournalError::Fenced)?) != receipt
    {
        return Err(JournalError::Fenced);
    }
    let signed = verdict_bytes(
        claim,
        &decode(&verdict["data"]["workspace"])?,
        &policy.rubric,
        passed,
    )
    .map_err(|_| JournalError::Fenced)?;
    let signature = Signature::from_bytes(&decode(&verdict["data"]["evidence"][0])?);
    VerifyingKey::from_bytes(&policy.verifier)
        .map_err(|_| JournalError::Fenced)?
        .verify_strict(&signed, &signature)
        .map_err(|_| JournalError::Fenced)
}

pub(crate) fn check(
    state: &State,
    claim: &Event,
    event: &Event,
    policy: &super::policy::Policy,
    request: &Approval,
) -> Result<(), JournalError> {
    let Event::QualifiedClaim {
        task,
        admission: Some(a),
        ..
    } = claim
    else {
        return Err(JournalError::Fenced);
    };
    let scope = a
        .authority_scope_sha256
        .as_ref()
        .ok_or(JournalError::Fenced)?;
    let rows = state
        .route_outcomes
        .get(&(task.clone(), scope.clone()))
        .map(Vec::as_slice)
        .unwrap_or_default();
    // B2 checks exact event equality on duplicate keys after the fence.
    if event == claim && state.receipts.contains_key(&request.idempotency) {
        return Ok(());
    }
    // A new generation is not a retry budget. Only a separately reviewed
    // successor of a cancelled, rejected attempt may repair this revision.
    let mut prior = state.events.iter().filter(|e| {
        matches!(e,
        Event::QualifiedClaim{task:t,revision,admission:Some(a),..}
        if t==task && *revision==request.expected_journal_revision
        && a.authority_scope_sha256.is_some() && *e!=claim)
    });
    let repair_refs: Vec<_> = request
        .evidence_refs
        .iter()
        .filter_map(|s| s.strip_prefix("repair:"))
        .collect();
    if let Some(
        previous_claim @ Event::QualifiedClaim {
            admission: Some(previous),
            paths,
            generation,
            receipt,
            source_revisions,
            snapshot_digest,
            ..
        },
    ) = prior.next()
    {
        let old = previous
            .authority_scope_sha256
            .as_ref()
            .ok_or(JournalError::Fenced)?;
        let rejected = state
            .route_outcomes
            .get(&(task.clone(), old.clone()))
            .and_then(|v| v.last())
            .ok_or(JournalError::Fenced)?;
        let expected = state
            .receipts
            .get(&format!("{old}:verdict"))
            .ok_or(JournalError::Fenced)?;
        confirm_verdict(previous_claim, rejected, expected, policy, false)?;
        if prior.next().is_some()
            || generation.checked_add(1) != Some(request.generation)
            || paths != &request.workspace_paths
            || source_revisions != &request.source_revisions
            || snapshot_digest != &request.snapshot_digest
            || receipt == &request.receipt
            || repair_refs != [expected.as_str()]
            || rejected["kind"] != "verdict"
            || rejected["data"]["result"] != "rejected"
            || rejected["attempt"] == request.attempt_id.as_deref().unwrap_or_default()
            || !state
                .events
                .iter()
                .any(|e| matches!(e,Event::Cancel{task:t,generation:g} if t==task && g==generation))
            || matches!(event,Event::RouteOutcomeEvidence{evidence,..} if evidence["kind"]=="start" && evidence["data"]["workspace"]!=rejected["data"]["workspace"])
        {
            return Err(JournalError::Fenced);
        }
    } else if !repair_refs.is_empty() {
        return Err(JournalError::Fenced);
    }
    match event {
        Event::QualifiedClaim { .. } if rows.is_empty() || state.events.contains(claim) => Ok(()),
        Event::RouteOutcomeEvidence { evidence, .. } => {
            let kind = evidence["kind"].as_str().ok_or(JournalError::Fenced)?;
            if kind == "finish"
                && rows.get(1).map(|v| &v["data"]["workspace"])
                    == Some(&evidence["data"]["workspace"])
            {
                return Err(JournalError::Fenced);
            }
            if ["decision", "start", "finish", "verdict"].get(rows.len()) != Some(&kind) {
                return Err(JournalError::Fenced);
            }
            Ok(())
        }
        Event::Commit {
            idempotency,
            receipt,
            ..
        } => {
            let verdict = rows
                .last()
                .filter(|v| {
                    rows.len() == 4 && v["kind"] == "verdict" && v["data"]["result"] == "accepted"
                })
                .ok_or(JournalError::Fenced)?;
            let workspace = verdict["data"]["workspace"]
                .as_str()
                .ok_or(JournalError::Fenced)?;
            confirm_verdict(claim, verdict, receipt, policy, true)?;
            if idempotency != &format!("{scope}:commit:{workspace}")
                || state.receipts.get(&format!("{scope}:verdict")) != Some(receipt)
            {
                return Err(JournalError::Fenced);
            }
            Ok(())
        }
        _ => Err(JournalError::Fenced),
    }
}
