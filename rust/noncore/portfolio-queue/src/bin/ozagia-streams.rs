use ozagia_portfolio_queue::streams::preview;
use std::io::{self, Read};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut raw = Vec::new();
    io::stdin().take(4194305).read_to_end(&mut raw)?;
    if raw.len() > 4194304 {
        return Err("oversized schedule".into());
    }
    let result = preview(serde_json::from_slice(&raw)?)?;
    serde_json::to_writer(io::stdout().lock(), &result)?;
    Ok(())
}
