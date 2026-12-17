//! Host supplied project visibility for the read-only project workspace API.
//!
//! This module does not authenticate principals or read grants. The host must
//! resolve identity and grants together, then construct `ProjectAccess` from
//! that trusted decision. System authority alone is intentionally not a
//! project grant.

use std::collections::BTreeMap;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ProjectRole {
    Viewer,
    Contributor,
    Approver,
    Owner,
}

impl ProjectRole {
    pub fn can_view(self) -> bool {
        true
    }
}

/// Visibility resolved by the trusted host for one authenticated request.
/// `all_registered` is an explicit grant (for example, the local token
/// operator), not an inference from system administration authority.
#[derive(Clone, Debug, Default, Eq, PartialEq)]
pub struct ProjectAccess {
    pub all_registered: bool,
    pub roles: BTreeMap<String, ProjectRole>,
}

impl ProjectAccess {
    pub fn all_registered() -> Self {
        Self {
            all_registered: true,
            roles: BTreeMap::new(),
        }
    }

    pub fn from_roles(roles: BTreeMap<String, ProjectRole>) -> Self {
        Self {
            all_registered: false,
            roles,
        }
    }

    /// `None` means the host may enumerate all registered projects. A role
    /// limited principal receives only IDs that are both granted and present.
    pub fn visible_ids<'a>(&self, registered: &'a [String]) -> Option<Vec<&'a str>> {
        if self.all_registered {
            return None;
        }
        Some(
            registered
                .iter()
                .filter(|project_id| {
                    self.roles
                        .get(project_id.as_str())
                        .copied()
                        .is_some_and(ProjectRole::can_view)
                })
                .map(String::as_str)
                .collect(),
        )
    }

    /// Conceal whether an ungranted project is registered: both cases return
    /// the same denial. Call this before invoking any project data source.
    pub fn authorize(&self, project_id: &str) -> Result<(), ProjectDenied> {
        if self.all_registered
            || self
                .roles
                .get(project_id)
                .copied()
                .is_some_and(ProjectRole::can_view)
        {
            Ok(())
        } else {
            Err(ProjectDenied)
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ProjectDenied;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn project_roles_filter_registered_projects_in_source_order() {
        let access = ProjectAccess::from_roles(BTreeMap::from([
            ("second".to_owned(), ProjectRole::Viewer),
            ("missing".to_owned(), ProjectRole::Owner),
            ("first".to_owned(), ProjectRole::Contributor),
        ]));
        let registered = vec!["first".to_owned(), "hidden".to_owned(), "second".to_owned()];
        assert_eq!(
            access.visible_ids(&registered),
            Some(vec!["first", "second"])
        );
    }

    #[test]
    fn system_authority_is_not_project_visibility() {
        let no_project_grants = ProjectAccess::default();
        assert_eq!(
            no_project_grants.visible_ids(&["known".into()]),
            Some(vec![])
        );
        assert_eq!(no_project_grants.authorize("known"), Err(ProjectDenied));
    }

    #[test]
    fn unknown_and_ungranted_projects_have_the_same_denial() {
        let access = ProjectAccess::from_roles(BTreeMap::from([(
            "allowed".to_owned(),
            ProjectRole::Viewer,
        )]));
        assert_eq!(
            access.authorize("registered-but-hidden"),
            Err(ProjectDenied)
        );
        assert_eq!(access.authorize("not-registered"), Err(ProjectDenied));
        assert_eq!(access.authorize("allowed"), Ok(()));
    }

    #[test]
    fn all_registered_visibility_is_explicit() {
        let access = ProjectAccess::all_registered();
        assert_eq!(access.visible_ids(&[]), None);
        assert_eq!(access.authorize("unlisted-project"), Ok(()));
    }
}
