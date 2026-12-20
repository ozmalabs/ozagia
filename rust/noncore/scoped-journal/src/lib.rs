//! Unix offline admission facade. The implementation lives beside the
//! journal so callers cannot submit arbitrary transitions with a custom fence.
#[cfg(unix)]
pub use ozagia_project_task_journal::scoped::*;
