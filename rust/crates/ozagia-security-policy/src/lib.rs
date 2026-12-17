//! Pure grant value behavior corresponding to `core/access.py`'s `Grants`.
//!
//! This crate deliberately does not parse registries or perform I/O, locking,
//! auditing, or grant mutations. Empty grants deny project access by default.
use std::collections::BTreeMap;

/// Project authorization roles, ordered from least to most privileged.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Role {
    Viewer,
    Contributor,
    Approver,
    Owner,
}

impl Role {
    pub const ALL: [Self; 4] = [Self::Viewer, Self::Contributor, Self::Approver, Self::Owner];

    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Viewer => "viewer",
            Self::Contributor => "contributor",
            Self::Approver => "approver",
            Self::Owner => "owner",
        }
    }
}

/// Immutable authorization values for one principal.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Grants {
    roles: BTreeMap<String, Role>,
    system: bool,
    everything: bool,
}

impl Grants {
    /// Equivalent value to Python's `LOCAL_OPERATOR` singleton.
    pub fn local_operator() -> Self {
        Self::new(std::iter::empty::<(String, Role)>(), false, true)
    }

    /// Equivalent value to Python's `NOBODY` singleton and the default grant.
    pub fn nobody() -> Self {
        Self::default()
    }

    /// Construct grants from project-role pairs. Repeated project IDs use the
    /// last supplied role, matching Python mapping construction semantics.
    pub fn new<I, S>(roles: I, system: bool, everything: bool) -> Self
    where
        I: IntoIterator<Item = (S, Role)>,
        S: Into<String>,
    {
        Self {
            roles: roles
                .into_iter()
                .map(|(id, role)| (id.into(), role))
                .collect(),
            system,
            everything,
        }
    }

    /// Return a project's explicit role, or `Owner` for the local operator.
    pub fn role(&self, project_id: &str) -> Option<Role> {
        if self.everything {
            Some(Role::Owner)
        } else {
            self.roles.get(project_id).copied()
        }
    }

    /// Whether the project's role meets the requested minimum role.
    pub fn allows(&self, project_id: &str, needed: Role) -> bool {
        self.role(project_id).is_some_and(|role| role >= needed)
    }

    /// Filter project IDs by visibility, preserving order and duplicates.
    pub fn visible<'a>(&self, project_ids: impl IntoIterator<Item = &'a str>) -> Vec<&'a str> {
        project_ids
            .into_iter()
            .filter(|id| self.role(id).is_some())
            .collect()
    }

    /// Whether system-wide operator views and administration are permitted.
    pub const fn system_allowed(&self) -> bool {
        self.everything || self.system
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn role(value: &str) -> Role {
        match value {
            "viewer" => Role::Viewer,
            "contributor" => Role::Contributor,
            "approver" => Role::Approver,
            "owner" => Role::Owner,
            other => panic!("unknown role {other}"),
        }
    }

    fn grants(everything: bool, system: bool, roles: &str) -> Grants {
        let parsed = roles
            .split(',')
            .filter(|entry| !entry.is_empty())
            .map(|entry| {
                let (project, value) = entry.split_once('=').unwrap();
                (project, role(value))
            });
        Grants::new(parsed, system, everything)
    }

    #[test]
    fn shared_grants_fixtures() {
        let fixtures = include_str!("../../../fixtures/grants.tsv");
        let mut count = 0;
        for line in fixtures
            .lines()
            .filter(|line| !line.is_empty() && !line.starts_with('#'))
        {
            let fields: Vec<&str> = line.split('|').collect();
            assert_eq!(fields.len(), 6, "bad fixture row: {line}");
            let (op, everything, system, roles, arg, expected) = (
                fields[0],
                fields[1] == "1",
                fields[2] == "1",
                fields[3],
                fields[4],
                fields[5],
            );
            let grants = grants(everything, system, roles);
            match op {
                "role" => assert_eq!(
                    grants.role(arg).map(Role::as_str),
                    (expected != "-").then_some(expected),
                    "{line}"
                ),
                "allows" => {
                    let (project, needed) = arg.split_once(',').unwrap();
                    assert_eq!(
                        grants.allows(project, role(needed)),
                        expected == "1",
                        "{line}"
                    );
                }
                "visible" => {
                    let input: Vec<&str> = if arg.is_empty() {
                        Vec::new()
                    } else {
                        arg.split(',').collect()
                    };
                    let output = grants.visible(input.iter().copied()).join(",");
                    assert_eq!(output, expected, "{line}");
                }
                "system" => assert_eq!(grants.system_allowed(), expected == "1", "{line}"),
                other => panic!("unknown fixture operation {other}"),
            }
            count += 1;
        }
        assert_eq!(count, 38);
    }

    #[test]
    fn constructor_uses_last_duplicate_project_role() {
        let grants = Grants::new([("p", Role::Viewer), ("p", Role::Owner)], false, false);
        assert_eq!(grants.role("p"), Some(Role::Owner));
    }

    #[test]
    fn named_default_values_match_python_constants() {
        let operator = Grants::local_operator();
        assert_eq!(operator.role("any-project"), Some(Role::Owner));
        assert!(operator.system_allowed());
        let nobody = Grants::nobody();
        assert_eq!(nobody.role("any-project"), None);
        assert!(!nobody.system_allowed());
    }
}
