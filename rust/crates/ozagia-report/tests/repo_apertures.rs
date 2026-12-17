use ozagia_report::{
    repo_apertures, repo_apertures_from_sources, MAX_APERTURE_SOURCE_BYTES,
    MAX_APERTURE_SOURCE_FILES, MAX_APERTURE_TOTAL_SOURCE_BYTES,
};
use serde_json::Value;

#[test]
fn shared_python_repository_aperture_cases_match() {
    let cases: Value =
        serde_json::from_str(include_str!("../fixtures/repo-apertures/cases.json")).unwrap();
    for case in cases.as_array().unwrap() {
        let sources = case["sources"]
            .as_array()
            .unwrap()
            .iter()
            .map(|source| {
                (
                    source["path"].as_str().unwrap().to_owned(),
                    source["content"].as_str().unwrap().as_bytes().to_vec(),
                )
            })
            .collect::<Vec<_>>();
        let actual = repo_apertures_from_sources(sources).unwrap();
        assert_eq!(
            serde_json::to_value(actual).unwrap(),
            case["expected"],
            "case {}",
            case["name"]
        );
    }
}

#[test]
fn repository_sources_add_and_recursively_override_apertures() {
    let result = repo_apertures_from_sources([
        (
            "custom.toml",
            b"title = \"Custom\"\ngrain = \"node\"\n[resolves]\nnodes = [\"File\"]\nedges = []\n[render]\nlayout = \"table\"\n".as_slice(),
        ),
        (
            "architecture.toml",
            b"id = \"architecture\"\ntitle = \"Repository architecture\"\n[limits]\nmax_nodes = 3\n".as_slice(),
        ),
        ("ignored.txt", b"not toml".as_slice()),
    ])
    .unwrap();

    assert_eq!(result.len(), 2);
    assert_eq!(result["custom"]["title"], "Custom");
    assert_eq!(result["custom"]["render"]["layout"], "table");
    assert_eq!(result["custom"]["limits"]["max_edges"], 1500);
    assert_eq!(result["architecture"]["title"], "Repository architecture");
    assert_eq!(result["architecture"]["limits"]["max_nodes"], 3);
    assert_eq!(result["architecture"]["limits"]["max_edges"], 1200);
    assert_eq!(result["architecture"]["grain"], "file");
    assert!(result["architecture"]["resolves"]["nodes"]
        .as_array()
        .unwrap()
        .contains(&serde_json::json!("Repo")));
}

#[test]
fn duplicate_ids_follow_sorted_path_order_and_errors_keep_source_path() {
    let duplicate = repo_apertures_from_sources([
        (
            "z-last.toml",
            b"id = \"shared\"\ntitle = \"Last\"".as_slice(),
        ),
        (
            "a-first.toml",
            b"id = \"shared\"\ntitle = \"First\"".as_slice(),
        ),
    ])
    .unwrap();
    assert_eq!(duplicate["shared"]["title"], "Last");

    let parse = repo_apertures_from_sources([("bad.toml", b"title = [".as_slice())])
        .unwrap_err()
        .to_string();
    assert!(parse.starts_with("bad.toml:"), "{parse}");

    let validation =
        repo_apertures_from_sources([("missing-title.toml", b"id = \"x\"".as_slice())])
            .unwrap_err()
            .to_string();
    assert!(
        validation.starts_with("missing-title.toml: title:"),
        "{validation}"
    );

    let datetime = repo_apertures_from_sources([("date.toml", b"title = 1979-05-27".as_slice())])
        .unwrap_err()
        .to_string();
    assert!(
        datetime.starts_with("date.toml: title: must be a string"),
        "{datetime}"
    );

    let encoding = repo_apertures_from_sources([("invalid-utf8.toml", &[0xff][..])])
        .unwrap_err()
        .to_string();
    assert!(encoding.starts_with("invalid-utf8.toml:"), "{encoding}");
}

#[test]
fn repository_source_inputs_are_bounded() {
    let too_many = (0..=MAX_APERTURE_SOURCE_FILES)
        .map(|index| (format!("{index}.toml"), b"".as_slice()))
        .collect::<Vec<_>>();
    assert!(repo_apertures_from_sources(too_many)
        .unwrap_err()
        .to_string()
        .contains("source files"));

    let too_large = vec![b' '; MAX_APERTURE_SOURCE_BYTES + 1];
    assert!(repo_apertures_from_sources([("large.toml", too_large)])
        .unwrap_err()
        .to_string()
        .contains("read limit"));

    let per_file = MAX_APERTURE_SOURCE_BYTES;
    let count = MAX_APERTURE_TOTAL_SOURCE_BYTES / per_file + 1;
    let total = (0..count)
        .map(|index| {
            let mut bytes = b"title = \"Bounded\"\n".to_vec();
            bytes.resize(per_file, b' ');
            (format!("{index}.toml"), bytes)
        })
        .collect::<Vec<_>>();
    assert!(repo_apertures_from_sources(total)
        .unwrap_err()
        .to_string()
        .contains("total limit"));
}

#[test]
fn repository_aperture_loader_reads_explicit_root_safely() {
    use std::fs;

    let root = std::env::temp_dir().join(format!("ozagia-report-apertures-{}", std::process::id()));
    let _ = fs::remove_dir_all(&root);
    assert!(repo_apertures(&root).unwrap().is_empty());

    let directory = root.join("ozagia/apertures");
    fs::create_dir_all(&directory).unwrap();
    fs::write(
        directory.join("architecture.toml"),
        b"id = \"architecture\"\ntitle = \"Local architecture\"\n[limits]\nmax_nodes = 7\n",
    )
    .unwrap();
    fs::write(directory.join("ignored.txt"), b"invalid toml = [").unwrap();
    let loaded = repo_apertures(&root).unwrap();
    assert_eq!(loaded["architecture"]["title"], "Local architecture");
    assert_eq!(loaded["architecture"]["limits"]["max_nodes"], 7);
    assert_eq!(loaded["architecture"]["limits"]["max_edges"], 1200);

    #[cfg(unix)]
    {
        use std::os::unix::fs::symlink;
        let linked_file_root = root.with_extension("linked-file");
        let _ = fs::remove_dir_all(&linked_file_root);
        let linked_file_dir = linked_file_root.join("ozagia/apertures");
        fs::create_dir_all(&linked_file_dir).unwrap();
        symlink(
            directory.join("architecture.toml"),
            linked_file_dir.join("architecture.toml"),
        )
        .unwrap();
        assert!(repo_apertures(&linked_file_root).is_err());
        let _ = fs::remove_dir_all(linked_file_root);

        let linked_root = root.with_extension("linked");
        let _ = fs::remove_dir_all(&linked_root);
        fs::create_dir_all(linked_root.join("ozagia")).unwrap();
        symlink(&directory, linked_root.join("ozagia/apertures")).unwrap();
        assert!(repo_apertures(&linked_root).is_err());
        let _ = fs::remove_dir_all(linked_root);
    }
    let _ = fs::remove_dir_all(root);
}

#[test]
fn discovered_aperture_parse_error_keeps_full_source_path() {
    use std::fs;

    let root = std::env::temp_dir().join(format!(
        "ozagia-report-aperture-error-{}",
        std::process::id()
    ));
    let _ = fs::remove_dir_all(&root);
    let directory = root.join("ozagia/apertures");
    fs::create_dir_all(&directory).unwrap();
    let source = directory.join("broken.toml");
    fs::write(&source, "title = [\n").unwrap();
    let error = repo_apertures(&root).unwrap_err().to_string();
    assert!(
        error.starts_with(&format!("{}: TOML parse error", source.display())),
        "{error}"
    );
    let _ = fs::remove_dir_all(root);
}
