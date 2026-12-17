//! Versioned optional Python extension over the pure edit-lossless library.
//!
//! This crate is a bridge feasibility pilot. It has no production caller.

use edit_lossless::{Leaf, LosslessText};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

fn leaves_into_python(text: LosslessText) -> Vec<(String, String)> {
    text.leaves
        .into_iter()
        .map(|leaf| (leaf.kind, leaf.text))
        .collect()
}

fn leaves_from_python(leaves: Vec<(String, String)>) -> Vec<Leaf> {
    leaves
        .into_iter()
        .map(|(kind, text)| Leaf::new(kind, text))
        .collect()
}

fn value_error(error: impl std::fmt::Display) -> PyErr {
    PyValueError::new_err(error.to_string())
}

#[pyfunction]
fn api_version() -> u32 {
    1
}

#[pyfunction]
fn from_lines(source: &str) -> Vec<(String, String)> {
    leaves_into_python(LosslessText::from_lines(source))
}

#[pyfunction]
#[pyo3(signature = (leaves, source=None))]
fn from_leaves(
    leaves: Vec<(String, String)>,
    source: Option<&str>,
) -> PyResult<Vec<(String, String)>> {
    LosslessText::new(leaves_from_python(leaves), source)
        .map(leaves_into_python)
        .map_err(value_error)
}

#[pyfunction]
fn render(leaves: Vec<(String, String)>) -> String {
    LosslessText {
        leaves: leaves_from_python(leaves),
    }
    .render()
}

#[pyfunction]
fn text_len(leaves: Vec<(String, String)>) -> usize {
    LosslessText {
        leaves: leaves_from_python(leaves),
    }
    .len()
}

#[pyfunction]
fn replace(
    leaves: Vec<(String, String)>,
    start: i64,
    end: i64,
    text: &str,
) -> PyResult<Vec<(String, String)>> {
    let mut document = LosslessText {
        leaves: leaves_from_python(leaves),
    };
    document.replace(start, end, text).map_err(value_error)?;
    Ok(leaves_into_python(document))
}

#[pyfunction]
fn insert(leaves: Vec<(String, String)>, at: i64, text: &str) -> PyResult<Vec<(String, String)>> {
    let mut document = LosslessText {
        leaves: leaves_from_python(leaves),
    };
    document.insert(at, text).map_err(value_error)?;
    Ok(leaves_into_python(document))
}

#[pyfunction]
fn delete(leaves: Vec<(String, String)>, start: i64, end: i64) -> PyResult<Vec<(String, String)>> {
    let mut document = LosslessText {
        leaves: leaves_from_python(leaves),
    };
    document.delete(start, end).map_err(value_error)?;
    Ok(leaves_into_python(document))
}

#[pyfunction]
fn cst_records(leaves: Vec<(String, String)>) -> Vec<(String, String, usize, usize, usize)> {
    LosslessText {
        leaves: leaves_from_python(leaves),
    }
    .cst_records()
    .into_iter()
    .map(|record| {
        (
            record.kind,
            record.text,
            record.start,
            record.end,
            record.child_index,
        )
    })
    .collect()
}

#[pyfunction]
fn stats(leaves: Vec<(String, String)>) -> Vec<(String, usize)> {
    LosslessText {
        leaves: leaves_from_python(leaves),
    }
    .stats()
}

#[pymodule]
fn ozagia_edit_v1(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(api_version, module)?)?;
    module.add_function(wrap_pyfunction!(from_lines, module)?)?;
    module.add_function(wrap_pyfunction!(from_leaves, module)?)?;
    module.add_function(wrap_pyfunction!(render, module)?)?;
    module.add_function(wrap_pyfunction!(text_len, module)?)?;
    module.add_function(wrap_pyfunction!(replace, module)?)?;
    module.add_function(wrap_pyfunction!(insert, module)?)?;
    module.add_function(wrap_pyfunction!(delete, module)?)?;
    module.add_function(wrap_pyfunction!(cst_records, module)?)?;
    module.add_function(wrap_pyfunction!(stats, module)?)?;
    Ok(())
}
