use ozagia_route_policy::{evaluate, Request};
use std::io::{self, Read};

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = Vec::new();
    const LIMIT: u64 = 16 * 1024 * 1024;
    io::stdin().take(LIMIT + 1).read_to_end(&mut input)?;
    if input.len() as u64 > LIMIT {
        return Err("route snapshot exceeds 16 MiB".into());
    }
    let request: Request = serde_json::from_slice(&input)?;
    let report = evaluate(request)?;
    serde_json::to_writer_pretty(io::stdout().lock(), &report)?;
    println!();
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("route-policy: {error}");
        std::process::exit(2);
    }
}
