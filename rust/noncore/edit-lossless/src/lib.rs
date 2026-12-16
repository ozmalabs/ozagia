//! Pure, lossless text leaves corresponding to `ozagia.edit.lossless`.
//!
//! This crate has no filesystem, parser, FFI, or Python dispatch authority.
//! Rust `str` accepts Unicode scalar values only, so Python strings containing
//! unpaired surrogates are outside this pilot's representation. The future
//! bridge must reject or encode those values explicitly. Range methods use
//! signed 64-bit indices; a bridge must preserve Python's arbitrary-size-int
//! error behavior before narrowing values to this pilot API.

use std::error::Error;
use std::fmt;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Leaf {
    pub kind: String,
    pub text: String,
}

impl Leaf {
    pub fn new(kind: impl Into<String>, text: impl Into<String>) -> Self {
        Self {
            kind: kind.into(),
            text: text.into(),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct LosslessError(String);

impl LosslessError {
    fn new(message: impl Into<String>) -> Self {
        Self(message.into())
    }
}

impl fmt::Display for LosslessError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl Error for LosslessError {}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CstRecord {
    pub kind: String,
    pub text: String,
    pub start: usize,
    pub end: usize,
    pub child_index: usize,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct LosslessText {
    pub leaves: Vec<Leaf>,
}

impl LosslessText {
    /// Construct leaves, optionally checking their concatenation against source.
    pub fn new(leaves: Vec<Leaf>, source: Option<&str>) -> Result<Self, LosslessError> {
        let rendered: String = leaves.iter().map(|leaf| leaf.text.as_str()).collect();
        if let Some(expected) = source {
            if rendered != expected {
                return Err(LosslessError::new(
                    "leaf structure does not round-trip the source",
                ));
            }
        }
        Ok(Self { leaves })
    }

    /// Split as Python `str.splitlines(keepends=True)`, including its complete
    /// set of line boundaries and its omission of a final empty segment.
    pub fn from_lines(source: &str) -> Self {
        let chars: Vec<char> = source.chars().collect();
        let mut leaves = Vec::new();
        let mut start = 0;
        let mut i = 0;
        while i < chars.len() {
            if is_line_boundary(chars[i]) {
                let end = if chars[i] == '\r' && chars.get(i + 1) == Some(&'\n') {
                    i + 2
                } else {
                    i + 1
                };
                leaves.push(Leaf::new(
                    "line",
                    chars[start..end].iter().collect::<String>(),
                ));
                start = end;
                i = end;
            } else {
                i += 1;
            }
        }
        if start < chars.len() {
            leaves.push(Leaf::new("line", chars[start..].iter().collect::<String>()));
        }
        Self { leaves }
    }

    pub fn render(&self) -> String {
        self.leaves.iter().map(|leaf| leaf.text.as_str()).collect()
    }

    /// Number of Unicode scalar values (Python `len(str)`), not UTF-8 bytes.
    pub fn len(&self) -> usize {
        self.leaves
            .iter()
            .map(|leaf| leaf.text.chars().count())
            .sum()
    }

    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }

    pub fn replace(&mut self, start: i64, end: i64, text: &str) -> Result<(), LosslessError> {
        let total = self.len();
        if start < 0 || end < start || end as u128 > total as u128 {
            return Err(LosslessError::new(format!(
                "range {start}:{end} outside 0:{total}"
            )));
        }
        let (start, end) = (start as usize, end as usize);

        let mut out = Vec::new();
        let mut pos = 0;
        let mut inserted = false;
        for leaf in &self.leaves {
            let leaf_len = leaf.text.chars().count();
            let lstart = pos;
            let lend = pos + leaf_len;
            pos = lend;
            if lend <= start && !(start == end && end == lend) {
                out.push(leaf.clone());
                continue;
            }
            if lstart >= end && !(start == end && start == lstart) {
                push_replacement(&mut out, &mut inserted, text);
                out.push(leaf.clone());
                continue;
            }
            if lstart < start {
                out.push(Leaf::new(
                    &leaf.kind,
                    scalar_slice(&leaf.text, 0, start - lstart),
                ));
            }
            push_replacement(&mut out, &mut inserted, text);
            if lend > end {
                out.push(Leaf::new(
                    &leaf.kind,
                    scalar_slice(&leaf.text, end - lstart, leaf_len),
                ));
            }
        }
        push_replacement(&mut out, &mut inserted, text);
        self.leaves = out;
        Ok(())
    }

    pub fn insert(&mut self, at: i64, text: &str) -> Result<(), LosslessError> {
        self.replace(at, at, text)
    }

    pub fn delete(&mut self, start: i64, end: i64) -> Result<(), LosslessError> {
        self.replace(start, end, "")
    }

    pub fn cst_records(&self) -> Vec<CstRecord> {
        let mut pos = 0;
        self.leaves
            .iter()
            .enumerate()
            .map(|(child_index, leaf)| {
                let start = pos;
                pos += leaf.text.chars().count();
                CstRecord {
                    kind: leaf.kind.clone(),
                    text: leaf.text.clone(),
                    start,
                    end: pos,
                    child_index,
                }
            })
            .collect()
    }

    /// Return ordered entries matching Python dict iteration order: base keys
    /// first, then kinds in first-seen order. Collisions update in place.
    pub fn stats(&self) -> Vec<(String, usize)> {
        let mut stats = vec![
            ("leaves".to_owned(), self.leaves.len()),
            ("chars".to_owned(), self.len()),
        ];
        let mut kinds = Vec::<(String, usize)>::new();
        for leaf in &self.leaves {
            if let Some((_, count)) = kinds.iter_mut().find(|(kind, _)| *kind == leaf.kind) {
                *count += 1;
            } else {
                kinds.push((leaf.kind.clone(), 1));
            }
        }
        for (kind, count) in kinds {
            if let Some((_, value)) = stats.iter_mut().find(|(key, _)| key == &kind) {
                *value = count;
            } else {
                stats.push((kind, count));
            }
        }
        stats
    }
}

fn push_replacement(out: &mut Vec<Leaf>, inserted: &mut bool, text: &str) {
    if !*inserted {
        if !text.is_empty() {
            out.push(Leaf::new("replacement", text));
        }
        *inserted = true;
    }
}

fn scalar_slice(text: &str, start: usize, end: usize) -> String {
    text.chars().skip(start).take(end - start).collect()
}

fn is_line_boundary(ch: char) -> bool {
    matches!(
        ch,
        '\n' | '\r'
            | '\u{000b}'
            | '\u{000c}'
            | '\u{001c}'
            | '\u{001d}'
            | '\u{001e}'
            | '\u{0085}'
            | '\u{2028}'
            | '\u{2029}'
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn decode_hex(value: &str) -> String {
        if value == "<empty>" {
            return String::new();
        }
        if value.is_empty() {
            return String::new();
        }
        let bytes: Vec<u8> = value
            .as_bytes()
            .chunks_exact(2)
            .map(|pair| {
                let digit = |byte: u8| match byte {
                    b'0'..=b'9' => byte - b'0',
                    b'a'..=b'f' => byte - b'a' + 10,
                    _ => panic!("invalid fixture hex"),
                };
                digit(pair[0]) * 16 + digit(pair[1])
            })
            .collect();
        String::from_utf8(bytes).expect("fixture is UTF-8")
    }

    fn fixture_rows(value: &str) -> impl Iterator<Item = Vec<&str>> {
        value
            .lines()
            .filter(|line| !line.is_empty() && !line.starts_with('#'))
            .map(|line| line.split('\t').collect())
    }

    fn fixture_leaves(value: &str) -> Vec<Leaf> {
        if value == "-" {
            return Vec::new();
        }
        value
            .split(';')
            .map(|entry| {
                let (kind, text) = entry.split_once('=').expect("kind=text fixture");
                Leaf::new(decode_hex(kind), decode_hex(text))
            })
            .collect()
    }

    #[test]
    fn shared_line_fixtures_match() {
        let fixture = include_str!("../fixtures/lines.tsv");
        for fields in fixture_rows(fixture) {
            let source = decode_hex(fields[0]);
            let expected: Vec<String> = if fields[1] == "-" {
                Vec::new()
            } else {
                fields[1].split(',').map(decode_hex).collect()
            };
            let actual = LosslessText::from_lines(&source);
            assert_eq!(
                actual
                    .leaves
                    .iter()
                    .map(|leaf| leaf.text.clone())
                    .collect::<Vec<_>>(),
                expected
            );
        }
    }

    #[test]
    fn shared_replacement_fixtures_match() {
        let fixture = include_str!("../fixtures/replacements.tsv");
        for fields in fixture_rows(fixture) {
            let mut actual = LosslessText::from_lines(&decode_hex(fields[0]));
            actual
                .replace(
                    fields[1].parse().unwrap(),
                    fields[2].parse().unwrap(),
                    &decode_hex(fields[3]),
                )
                .unwrap();
            assert_eq!(actual.render(), decode_hex(fields[4]));
            assert_eq!(actual.leaves, fixture_leaves(fields[5]));
        }
    }

    #[test]
    fn shared_snapshot_fixtures_match_cst_and_ordered_stats() {
        let fixture = include_str!("../fixtures/snapshots.tsv");
        for fields in fixture_rows(fixture) {
            let leaves = fixture_leaves(fields[0]);
            let text = LosslessText::new(leaves, None).unwrap();
            let expected_records: Vec<CstRecord> = fields[1]
                .split(';')
                .map(|entry| {
                    let parts: Vec<_> = entry.split(',').collect();
                    CstRecord {
                        kind: decode_hex(parts[0]),
                        text: decode_hex(parts[1]),
                        start: parts[2].parse().unwrap(),
                        end: parts[3].parse().unwrap(),
                        child_index: parts[4].parse().unwrap(),
                    }
                })
                .collect();
            let expected_stats: Vec<(String, usize)> = fields[2]
                .split(';')
                .map(|entry| {
                    let (key, value) = entry.split_once('=').expect("key=count fixture");
                    (decode_hex(key), value.parse().unwrap())
                })
                .collect();
            assert_eq!(text.cst_records(), expected_records);
            assert_eq!(text.stats(), expected_stats);
        }
    }

    #[test]
    fn shared_error_fixtures_match_python_messages_without_mutation() {
        let fixture = include_str!("../fixtures/errors.tsv");
        for fields in fixture_rows(fixture) {
            let result = if fields[0] == "construct" {
                LosslessText::new(fixture_leaves(fields[2]), Some(&decode_hex(fields[1])))
                    .map(|_| ())
            } else {
                let mut text = LosslessText::from_lines(&decode_hex(fields[1]));
                let before = text.clone();
                let result = text.replace(
                    fields[3].parse().unwrap(),
                    fields[4].parse().unwrap(),
                    &decode_hex(fields[5]),
                );
                assert_eq!(text, before);
                result
            };
            assert_eq!(result.unwrap_err().to_string(), fields[6]);
        }
    }

    fn leaves(parts: &[(&str, &str)]) -> Vec<Leaf> {
        parts
            .iter()
            .map(|(kind, text)| Leaf::new(*kind, *text))
            .collect()
    }

    #[test]
    fn line_constructor_matches_python_splitlines_keepends_contract() {
        let cases = [
            ("", vec![]),
            ("plain", vec!["plain"]),
            ("a\n", vec!["a\n"]),
            ("\n", vec!["\n"]),
            ("a\n\n", vec!["a\n", "\n"]),
            ("a\rb\r\n", vec!["a\r", "b\r\n"]),
            ("a\rb", vec!["a\r", "b"]),
            ("a\u{000b}b\u{000c}c", vec!["a\u{000b}", "b\u{000c}", "c"]),
            (
                "a\u{001c}b\u{001d}c\u{001e}d",
                vec!["a\u{001c}", "b\u{001d}", "c\u{001e}", "d"],
            ),
            (
                "a\u{0085}b\u{2028}c\u{2029}",
                vec!["a\u{0085}", "b\u{2028}", "c\u{2029}"],
            ),
            ("\r\n\n", vec!["\r\n", "\n"]),
            ("\u{0000}x", vec!["\u{0000}x"]),
        ];
        for (source, expected) in cases {
            let text = LosslessText::from_lines(source);
            assert_eq!(
                text.leaves
                    .iter()
                    .map(|leaf| leaf.text.as_str())
                    .collect::<Vec<_>>(),
                expected,
                "source {source:?}"
            );
            assert_eq!(text.render(), source);
        }
    }

    #[test]
    fn constructor_round_trips_and_rejects_malformed_source() {
        let src = "α\r\nβ";
        assert_eq!(
            LosslessText::new(leaves(&[("word", "α"), ("gap", "\r\nβ")]), Some(src))
                .unwrap()
                .render(),
            src
        );
        assert_eq!(
            LosslessText::new(leaves(&[("x", "wrong")]), Some("right"))
                .unwrap_err()
                .to_string(),
            "leaf structure does not round-trip the source"
        );
        assert_eq!(
            LosslessText::new(leaves(&[("word", "abc")]), None)
                .unwrap()
                .render(),
            "abc"
        );
    }

    #[test]
    fn replace_handles_boundaries_interiors_and_empty_ranges() {
        let mut text =
            LosslessText::new(leaves(&[("a", "ab"), ("b", "CD")]), Some("abCD")).unwrap();
        text.replace(0, 2, "X").unwrap();
        assert_eq!(text.leaves, leaves(&[("replacement", "X"), ("b", "CD")]));
        text.replace(2, 3, "Y").unwrap();
        assert_eq!(text.render(), "XCY");
        text.replace(1, 2, "").unwrap();
        assert_eq!(text.render(), "XY");
        text.replace(1, 1, "!").unwrap();
        assert_eq!(text.render(), "X!Y");
        text.replace(3, 3, "end").unwrap();
        assert_eq!(text.render(), "X!Yend");
        text.replace(0, 0, "start").unwrap();
        assert_eq!(text.render(), "startX!Yend");
    }

    #[test]
    fn insertion_deletion_and_empty_leaves_follow_python_leaf_boundaries() {
        let mut text = LosslessText::new(
            leaves(&[("left", "ab"), ("empty", ""), ("right", "cd")]),
            Some("abcd"),
        )
        .unwrap();
        text.insert(2, "!").unwrap();
        assert_eq!(
            text.leaves,
            leaves(&[("left", "ab"), ("replacement", "!"), ("right", "cd")])
        );
        text.delete(0, 2).unwrap();
        text.delete(1, 3).unwrap();
        assert_eq!(text.render(), "!");
        text.delete(0, 1).unwrap();
        assert!(text.leaves.is_empty());
        let mut empty = LosslessText::from_lines("");
        empty.insert(0, "x").unwrap();
        assert_eq!(empty.leaves, leaves(&[("replacement", "x")]));
        empty.delete(0, 1).unwrap();
        assert!(empty.leaves.is_empty());

        // Python's loop drops a zero-length leaf exactly at an insertion
        // boundary, but retains zero-length leaves on the non-boundary side.
        let mut boundary = LosslessText::new(
            leaves(&[
                ("empty-left", ""),
                ("left", "ab"),
                ("empty-edge", ""),
                ("right", "cd"),
                ("empty-right", ""),
            ]),
            Some("abcd"),
        )
        .unwrap();
        boundary.insert(2, "!").unwrap();
        assert_eq!(
            boundary.leaves,
            leaves(&[
                ("empty-left", ""),
                ("left", "ab"),
                ("replacement", "!"),
                ("right", "cd"),
                ("empty-right", "")
            ])
        );

        // Empty replacement is still a deletion operation on the leaf list:
        // a zero-width edit inside a leaf splits that leaf, even for empty text.
        let mut split = LosslessText::new(leaves(&[("body", "ab")]), Some("ab")).unwrap();
        split.replace(1, 1, "").unwrap();
        assert_eq!(split.leaves, leaves(&[("body", "a"), ("body", "b")]));
    }

    #[test]
    fn unicode_scalar_offsets_records_and_stats_match_python_len() {
        let mut text =
            LosslessText::new(leaves(&[("token", "A😀"), ("trivia", "é𝄞")]), Some("A😀é𝄞"))
                .unwrap();
        assert_eq!(text.len(), 4);
        assert_eq!(text.render().len(), 11); // UTF-8 bytes differ from Python len.
        assert_eq!(
            text.cst_records(),
            vec![
                CstRecord {
                    kind: "token".into(),
                    text: "A😀".into(),
                    start: 0,
                    end: 2,
                    child_index: 0
                },
                CstRecord {
                    kind: "trivia".into(),
                    text: "é𝄞".into(),
                    start: 2,
                    end: 4,
                    child_index: 1
                },
            ]
        );
        assert_eq!(
            text.stats(),
            vec![
                ("leaves".into(), 2),
                ("chars".into(), 4),
                ("token".into(), 1),
                ("trivia".into(), 1),
            ]
        );
        text.replace(1, 3, "ø").unwrap();
        assert_eq!(text.render(), "Aø𝄞");
    }

    #[test]
    fn stats_kind_names_overwrite_python_base_keys() {
        let text =
            LosslessText::new(leaves(&[("leaves", "x"), ("chars", "yz")]), Some("xyz")).unwrap();
        assert_eq!(
            text.stats(),
            vec![("leaves".into(), 1), ("chars".into(), 1)]
        );
        assert_eq!(
            LosslessText::new(leaves(&[("chars", "x"), ("chars", "y")]), Some("xy"))
                .unwrap()
                .stats(),
            vec![("leaves".into(), 2), ("chars".into(), 2)]
        );
        assert_eq!(
            LosslessText::new(
                leaves(&[
                    ("zeta", "1"),
                    ("alpha", "2"),
                    ("zeta", "3"),
                    ("leaves", "4")
                ]),
                Some("1234"),
            )
            .unwrap()
            .stats(),
            vec![
                ("leaves".into(), 1),
                ("chars".into(), 4),
                ("zeta".into(), 2),
                ("alpha".into(), 1),
            ]
        );
    }

    #[test]
    fn invalid_ranges_have_python_error_text_and_do_not_mutate() {
        let mut text = LosslessText::from_lines("abc");
        for (start, end, message) in [
            (-1_i64, 0_i64, "range -1:0 outside 0:3"),
            (2, 1, "range 2:1 outside 0:3"),
            (0, 4, "range 0:4 outside 0:3"),
        ] {
            let before = text.clone();
            let err = text.replace(start, end, "x").unwrap_err();
            assert_eq!(err.to_string(), message);
            assert_eq!(text, before);
        }
        let mut empty = LosslessText::from_lines("");
        assert_eq!(
            empty.replace(0, 1, "x").unwrap_err().to_string(),
            "range 0:1 outside 0:0"
        );
    }
}
