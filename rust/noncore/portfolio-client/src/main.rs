use serde_json::Value;
use std::io::{self, Read};

const MAX_INPUT_BYTES: u64 = 16 * 1024 * 1024;

fn usage() -> &'static str {
    "usage: ozagia-portfolio <brief TASK_ID|impact QUERY|critical-path|queue> < graph.json>"
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let command = args.next().ok_or(usage())?;
    let argument = args.next();
    if args.next().is_some() {
        return Err(usage().into());
    }
    match (command.as_str(), argument.as_deref()) {
        ("brief" | "impact", Some(value)) if !value.trim().is_empty() => {}
        ("critical-path", None) | ("queue", None) => {}
        _ => return Err(usage().into()),
    }

    let mut bytes = Vec::new();
    io::stdin()
        .take(MAX_INPUT_BYTES + 1)
        .read_to_end(&mut bytes)?;
    if bytes.len() as u64 > MAX_INPUT_BYTES {
        return Err("portfolio snapshot exceeds 16 MiB".into());
    }
    let graph = std::str::from_utf8(&bytes)?;
    let output = match (command.as_str(), argument) {
        ("brief", Some(task_id)) => {
            let value: Value =
                serde_json::from_str(&ozagia_portfolio_view::brief(graph, &task_id)?)?;
            value
        }
        ("impact", Some(query)) => {
            let value: Value =
                serde_json::from_str(&ozagia_portfolio_view::impact(graph, &query)?)?;
            value
        }
        ("critical-path", None) => {
            serde_json::from_str(&ozagia_portfolio_view::critical_path(graph)?)?
        }
        ("queue", None) => serde_json::to_value(ozagia_portfolio_queue::project(graph)?)?,
        _ => return Err(usage().into()),
    };
    serde_json::to_writer_pretty(io::stdout().lock(), &output)?;
    println!();
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("ozagia-portfolio: {error}");
        std::process::exit(2);
    }
}
