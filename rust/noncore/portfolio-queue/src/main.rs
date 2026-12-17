use ozagia_portfolio_queue::project;
use std::io::{self, Read};

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = Vec::new();
    const LIMIT: u64 = 16 * 1024 * 1024;
    io::stdin().take(LIMIT + 1).read_to_end(&mut input)?;
    if input.len() as u64 > LIMIT {
        return Err("portfolio snapshot exceeds 16 MiB".into());
    }
    let input = std::str::from_utf8(&input)?;
    let queue = project(input)?;
    serde_json::to_writer_pretty(io::stdout().lock(), &queue)?;
    println!();
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("portfolio-queue: {error}");
        std::process::exit(2);
    }
}
