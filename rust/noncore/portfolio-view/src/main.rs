use std::io::{self, Read};

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let command = args
        .next()
        .ok_or("usage: ozagia-portfolio-view <brief|impact> <argument>")?;
    let argument = args.next().ok_or("missing task ID or impact query")?;
    if args.next().is_some() {
        return Err("unexpected extra arguments".into());
    }
    let mut input = Vec::new();
    const LIMIT: u64 = 16 * 1024 * 1024;
    io::stdin().take(LIMIT + 1).read_to_end(&mut input)?;
    if input.len() as u64 > LIMIT {
        return Err("portfolio snapshot exceeds 16 MiB".into());
    }
    let input = std::str::from_utf8(&input)?;
    let output = match command.as_str() {
        "brief" => ozagia_portfolio_view::brief(input, &argument)?,
        "impact" => ozagia_portfolio_view::impact(input, &argument)?,
        _ => return Err("command must be brief or impact".into()),
    };
    println!("{output}");
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("portfolio-view: {error}");
        std::process::exit(2);
    }
}
