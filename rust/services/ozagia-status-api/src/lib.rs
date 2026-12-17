//! Isolated Axum binding for the read-only `/api/status` route boundary.
//!
//! The host must provide a trusted authenticator and the actual status source.
//! This crate does not parse credentials itself, create identity from headers,
//! compose repository status, persist state, or dispatch operations.

use std::{collections::BTreeMap, path::PathBuf, sync::Arc};

use axum::{
    body::Body,
    extract::{Extension, State},
    http::{header, HeaderMap, HeaderValue, Request, StatusCode, Uri},
    middleware::{self, Next},
    response::Response,
    routing::get,
    Router,
};
use ozagia_report::ViewOptions;
use serde_json::{json, Value};

pub mod project_access;

pub const DEFAULT_TOP: usize = 10;
pub const MAX_TOP: usize = 50;
const MAX_QUERY_BYTES: usize = 4096;
const MAX_QUERY_PARAMS: usize = 32;
const MAX_PARAM_KEY: usize = 64;
const MAX_PARAM_VALUE: usize = 1024;
const CONSOLE_CSP: &str = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";

/// Authentication result emitted by the host after validating headers,
/// cookies, and any supported query credential.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum AuthOutcome {
    Anonymous,
    /// The host explicitly enabled public read-only access for this request.
    PublicReadOnly,
    OidcSignInRequired,
    SystemToken,
    SystemOidc,
    NonSystemOidc,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct AuthContext {
    pub outcome: AuthOutcome,
    /// Produced by the same trusted host decision as `outcome`.
    pub project_access: Option<project_access::ProjectAccess>,
}

impl From<AuthOutcome> for AuthContext {
    fn from(outcome: AuthOutcome) -> Self {
        Self {
            outcome,
            project_access: None,
        }
    }
}

pub trait Authenticator: Send + Sync + 'static {
    fn authenticate(&self, headers: &HeaderMap, uri: &Uri) -> AuthOutcome;

    /// Hosts may provide project grants together with the verified identity.
    /// The default deliberately provides no project grants, so the optional
    /// project route fails closed for legacy authenticators.
    fn authenticate_context(&self, headers: &HeaderMap, uri: &Uri) -> AuthContext {
        self.authenticate(headers, uri).into()
    }
}

pub trait StatusSource: Send + Sync + 'static {
    fn status(&self, top: usize) -> Result<Value, StatusSourceError>;
}

pub trait ApertureSource: Send + Sync + 'static {
    fn apertures(&self) -> Result<Value, ApertureSourceError>;
}

/// Filesystem-backed aperture catalog with explicit project scope and bounded
/// no-follow reads. The Python-compatible resolver remains pure; this source
/// owns only safe discovery and byte loading.
pub struct FilesystemApertureSource {
    project_root: PathBuf,
}

impl FilesystemApertureSource {
    pub fn new(project_root: PathBuf) -> Self {
        Self { project_root }
    }
}

impl ApertureSource for FilesystemApertureSource {
    fn apertures(&self) -> Result<Value, ApertureSourceError> {
        const MAX_DIRECTORY_ENTRIES: usize = 512;
        const MAX_FILES: usize = 128;
        const MAX_FILE_BYTES: i64 = 64 * 1024;
        const MAX_TOTAL_BYTES: usize = 4 * 1024 * 1024;

        let directory = self.project_root.join("ozagia/apertures");
        let names = match ozagia_fs::read_directory_names(
            &self.project_root,
            &directory,
            MAX_DIRECTORY_ENTRIES,
        ) {
            Ok(names) => names,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                return resolved_apertures(&[]);
            }
            Err(_) => return Err(ApertureSourceError),
        };
        let mut overrides = Vec::new();
        let mut total_bytes = 0usize;
        for name in names {
            let Some(filename) = name.to_str() else {
                return Err(ApertureSourceError);
            };
            if !filename.ends_with(".toml") {
                continue;
            }
            if overrides.len() >= MAX_FILES {
                return Err(ApertureSourceError);
            }
            let bytes = ozagia_fs::read_bytes(
                &self.project_root,
                &directory.join(filename),
                MAX_FILE_BYTES,
            )
            .map_err(|_| ApertureSourceError)?;
            total_bytes = total_bytes
                .checked_add(bytes.len())
                .filter(|total| *total <= MAX_TOTAL_BYTES)
                .ok_or(ApertureSourceError)?;
            let contents = String::from_utf8(bytes).map_err(|_| ApertureSourceError)?;
            overrides.push((filename.to_owned(), contents));
        }
        resolved_apertures(&overrides)
    }
}

fn resolved_apertures(overrides: &[(String, String)]) -> Result<Value, ApertureSourceError> {
    let catalog = ozagia_report::resolve_apertures(overrides).map_err(|_| ApertureSourceError)?;
    let entries = catalog.into_iter().collect::<serde_json::Map<_, _>>();
    Ok(Value::Object(entries))
}

pub trait ResourceSource: Send + Sync + 'static {
    fn resources(&self) -> Result<Value, ResourceSourceError>;
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ProjectQuery {
    pub project_id: Option<String>,
    /// None means all registered projects under an explicit all-project grant.
    pub visible_project_ids: Option<Vec<String>>,
    pub limit: usize,
}

pub trait ProjectSource: Send + Sync + 'static {
    /// Host projection must apply the supplied visibility filter before it
    /// returns project data.
    fn projects(&self, query: &ProjectQuery) -> Result<Value, ProjectSourceError>;

    /// Whether the host accepts local writes before project-role checks.
    /// The route combines this with the authenticated caller state, matching
    /// the Python console's `local_writes` response field.
    fn local_writes_enabled(&self) -> bool {
        false
    }
}

/// Parameters for one read-only graph view. The host source owns graph and
/// aperture loading and must apply its bounded filesystem policy.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ViewRequest {
    pub aperture: String,
    pub depth: Option<usize>,
    pub node: Option<String>,
}

pub trait ViewSource: Send + Sync + 'static {
    fn view(&self, request: &ViewRequest) -> Result<Value, ViewSourceError>;
}

/// Host-composed graph view source using bounded, no-follow filesystem reads
/// and the pure Rust report projection. The host supplies explicit project and
/// state roots, graph path/size bound, and the already-authorized aperture
/// catalog; this type performs no environment or target-project discovery.
pub struct ReportViewSource {
    project_root: PathBuf,
    state_root: PathBuf,
    graph_relative_path: PathBuf,
    max_graph_bytes: i64,
    apertures: Arc<dyn ApertureSource>,
}

impl ReportViewSource {
    pub fn new(
        project_root: PathBuf,
        state_root: PathBuf,
        graph_relative_path: PathBuf,
        max_graph_bytes: i64,
        apertures: Arc<dyn ApertureSource>,
    ) -> Self {
        Self {
            project_root,
            state_root,
            graph_relative_path,
            max_graph_bytes,
            apertures,
        }
    }

    /// Build a view source using the shared Rust state-directory rule and an
    /// explicitly supplied environment snapshot value. This performs no
    /// process-environment lookup; the host decides which override applies.
    pub fn for_project_root(
        project_root: PathBuf,
        state_dir_override: Option<PathBuf>,
        graph_relative_path: PathBuf,
        max_graph_bytes: i64,
        apertures: Arc<dyn ApertureSource>,
    ) -> Self {
        let state_root = ozagia_config::state_dir(&project_root, state_dir_override.as_deref());
        Self::new(
            project_root,
            state_root,
            graph_relative_path,
            max_graph_bytes,
            apertures,
        )
    }
}

impl ViewSource for ReportViewSource {
    fn view(&self, request: &ViewRequest) -> Result<Value, ViewSourceError> {
        let graph_path = self.state_root.join(&self.graph_relative_path);
        let bytes = ozagia_fs::read_bytes(&self.state_root, &graph_path, self.max_graph_bytes)
            .map_err(|error| match error {
                ozagia_fs::ReadError::Io(error) if error.kind() == std::io::ErrorKind::NotFound => {
                    ViewSourceError::MissingGraph
                }
                ozagia_fs::ReadError::ExceededLimit | ozagia_fs::ReadError::NegativeLimit => {
                    ViewSourceError::InvalidGraph
                }
                ozagia_fs::ReadError::Io(_) => ViewSourceError::Unavailable,
            })?;
        let graph: Value =
            serde_json::from_slice(&bytes).map_err(|_| ViewSourceError::InvalidGraph)?;
        if !graph.is_object() {
            return Err(ViewSourceError::InvalidGraph);
        }
        let catalog = self
            .apertures
            .apertures()
            .map_err(|_| ViewSourceError::Unavailable)?;
        let definitions = catalog.as_object().ok_or(ViewSourceError::Unavailable)?;
        let aperture = definitions
            .get(&request.aperture)
            .ok_or(ViewSourceError::UnknownAperture)?;
        let options = ViewOptions {
            root: Some(self.project_root.to_string_lossy().into_owned()),
            depth: request.depth.map(|depth| Value::from(depth as u64)),
            scope_root: request.node.clone().map(Value::String),
            source: Some(graph_path.to_string_lossy().into_owned()),
        };
        ozagia_report::build_view(&graph, aperture, &options)
            .map_err(|_| ViewSourceError::InvalidView)
    }
}

#[derive(Clone, Copy, Eq, PartialEq)]
pub struct StatusSourceError;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ApertureSourceError;

#[derive(Clone, Copy, Eq, PartialEq)]
pub struct ResourceSourceError;

#[derive(Clone, Copy, Eq, PartialEq)]
pub struct ProjectSourceError;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ViewSourceError {
    MissingGraph,
    InvalidGraph,
    UnknownAperture,
    InvalidView,
    Unavailable,
}

#[derive(Default)]
pub struct OptionalReadSources {
    pub apertures: Option<Arc<dyn ApertureSource>>,
    pub resources: Option<Arc<dyn ResourceSource>>,
    pub view: Option<Arc<dyn ViewSource>>,
    pub projects: Option<Arc<dyn ProjectSource>>,
}

#[derive(Clone)]
struct ApiState {
    authenticator: Arc<dyn Authenticator>,
    source: Arc<dyn StatusSource>,
    aperture_source: Option<Arc<dyn ApertureSource>>,
    resource_source: Option<Arc<dyn ResourceSource>>,
    view_source: Option<Arc<dyn ViewSource>>,
    project_source: Option<Arc<dyn ProjectSource>>,
}

/// Build a single-route router over explicitly supplied trusted boundaries.
pub fn router(authenticator: Arc<dyn Authenticator>, source: Arc<dyn StatusSource>) -> Router {
    build_router(authenticator, source, None, None, None, None)
}

/// Build the read-only status and aperture routes over injected sources.
/// The host remains responsible for constructing sources with appropriate
/// repository scope and filesystem policy.
pub fn router_with_apertures(
    authenticator: Arc<dyn Authenticator>,
    source: Arc<dyn StatusSource>,
    aperture_source: Arc<dyn ApertureSource>,
) -> Router {
    router_with_read_sources(
        authenticator,
        source,
        OptionalReadSources {
            apertures: Some(aperture_source),
            resources: None,
            view: None,
            projects: None,
        },
    )
}

/// Build the read-only status and resource routes over injected sources.
pub fn router_with_resources(
    authenticator: Arc<dyn Authenticator>,
    source: Arc<dyn StatusSource>,
    resource_source: Arc<dyn ResourceSource>,
) -> Router {
    router_with_read_sources(
        authenticator,
        source,
        OptionalReadSources {
            apertures: None,
            resources: Some(resource_source),
            view: None,
            projects: None,
        },
    )
}

/// Build the existing read routes plus the project workspace route. The host
/// authenticator must override `authenticate_context` to provide grants from
/// the same verified principal decision; legacy authenticators fail closed.
pub fn router_with_projects(
    authenticator: Arc<dyn Authenticator>,
    source: Arc<dyn StatusSource>,
    project_source: Arc<dyn ProjectSource>,
) -> Router {
    router_with_read_sources(
        authenticator,
        source,
        OptionalReadSources {
            projects: Some(project_source),
            ..OptionalReadSources::default()
        },
    )
}

/// Build the read-only routes for every supplied source.
pub fn router_with_read_sources(
    authenticator: Arc<dyn Authenticator>,
    source: Arc<dyn StatusSource>,
    additional: OptionalReadSources,
) -> Router {
    build_router(
        authenticator,
        source,
        additional.apertures,
        additional.resources,
        additional.view,
        additional.projects,
    )
}

/// Build the existing read routes plus a scoped graph-view route.
pub fn router_with_view(
    authenticator: Arc<dyn Authenticator>,
    source: Arc<dyn StatusSource>,
    view_source: Arc<dyn ViewSource>,
) -> Router {
    router_with_read_sources(
        authenticator,
        source,
        OptionalReadSources {
            apertures: None,
            resources: None,
            view: Some(view_source),
            projects: None,
        },
    )
}

/// Build the opt-in filesystem-backed aperture and graph-view routes.
///
/// One aperture source instance backs both routes, so the catalog listing and
/// `/api/view` observe the same project overrides. Project root and state-dir
/// override are explicit host inputs; this function reads no environment.
pub fn router_with_filesystem_view(
    authenticator: Arc<dyn Authenticator>,
    source: Arc<dyn StatusSource>,
    project_root: PathBuf,
    state_dir_override: Option<PathBuf>,
    graph_relative_path: PathBuf,
    max_graph_bytes: i64,
) -> Router {
    let aperture_source: Arc<dyn ApertureSource> =
        Arc::new(FilesystemApertureSource::new(project_root.clone()));
    let view_source: Arc<dyn ViewSource> = Arc::new(ReportViewSource::for_project_root(
        project_root,
        state_dir_override,
        graph_relative_path,
        max_graph_bytes,
        aperture_source.clone(),
    ));
    router_with_read_sources(
        authenticator,
        source,
        OptionalReadSources {
            apertures: Some(aperture_source),
            resources: None,
            view: Some(view_source),
            projects: None,
        },
    )
}

fn build_router(
    authenticator: Arc<dyn Authenticator>,
    source: Arc<dyn StatusSource>,
    aperture_source: Option<Arc<dyn ApertureSource>>,
    resource_source: Option<Arc<dyn ResourceSource>>,
    view_source: Option<Arc<dyn ViewSource>>,
    project_source: Option<Arc<dyn ProjectSource>>,
) -> Router {
    let state = ApiState {
        authenticator,
        source,
        aperture_source,
        resource_source,
        view_source,
        project_source,
    };
    let mut router = Router::new().route(
        "/api/status",
        get(get_status)
            .head(head_status)
            .fallback(method_not_allowed),
    );
    if state.aperture_source.is_some() {
        router = router.route(
            "/api/apertures",
            get(get_apertures)
                .head(head_apertures)
                .fallback(method_not_allowed),
        );
    }
    if state.resource_source.is_some() {
        router = router.route(
            "/api/resources",
            get(get_resources)
                .head(head_resources)
                .fallback(method_not_allowed),
        );
    }
    if state.view_source.is_some() {
        router = router.route(
            "/api/view",
            get(get_view).head(head_view).fallback(method_not_allowed),
        );
    }
    if state.project_source.is_some() {
        router = router.route(
            "/api/projects",
            get(get_projects)
                .head(head_projects)
                .fallback(method_not_allowed),
        );
    }
    router
        .layer(middleware::from_fn_with_state(state.clone(), authenticate))
        .with_state(state)
}

async fn authenticate(
    State(state): State<ApiState>,
    mut request: Request<Body>,
    next: Next,
) -> Response {
    let head = request.method() == axum::http::Method::HEAD;
    let query = match parse_query(request.uri().query()) {
        Ok(query) => query,
        Err(error) => {
            return error_response(error.status, error.code, &error.message, head);
        }
    };
    let authentication = state
        .authenticator
        .authenticate_context(request.headers(), request.uri());
    let outcome = authentication.outcome;
    request.extensions_mut().insert(authentication);
    request.extensions_mut().insert(query);
    match outcome {
        AuthOutcome::Anonymous => error_response(
            StatusCode::UNAUTHORIZED,
            "unauthorized",
            "authentication required",
            head,
        ),
        AuthOutcome::OidcSignInRequired => error_response(
            StatusCode::UNAUTHORIZED,
            "signin_required",
            "sign in to use this console",
            head,
        ),
        AuthOutcome::NonSystemOidc
            if state.view_source.is_some() && request.uri().path() == "/api/view" =>
        {
            next.run(request).await
        }
        AuthOutcome::PublicReadOnly
            if state.view_source.is_some() && request.uri().path() == "/api/view" =>
        {
            next.run(request).await
        }
        AuthOutcome::NonSystemOidc | AuthOutcome::PublicReadOnly
            if state.project_source.is_some()
                && request.uri().path() == "/api/projects"
                && request
                    .extensions()
                    .get::<AuthContext>()
                    .and_then(|context| context.project_access.as_ref())
                    .is_some() =>
        {
            next.run(request).await
        }
        AuthOutcome::NonSystemOidc | AuthOutcome::PublicReadOnly => error_response(
            StatusCode::FORBIDDEN,
            "forbidden",
            "system access required",
            head,
        ),
        AuthOutcome::SystemToken | AuthOutcome::SystemOidc => next.run(request).await,
    }
}

async fn get_view(
    State(state): State<ApiState>,
    Extension(query): Extension<RawQuery>,
) -> Response {
    view_response(state, query, false)
}

async fn head_view(
    State(state): State<ApiState>,
    Extension(query): Extension<RawQuery>,
) -> Response {
    view_response(state, query, true)
}

fn view_response(state: ApiState, query: RawQuery, head: bool) -> Response {
    let request = match parse_view_request(&query) {
        Ok(request) => request,
        Err(error) => return error_response(error.status, error.code, &error.message, head),
    };
    let Some(source) = state.view_source else {
        return error_response(StatusCode::NOT_FOUND, "not_found", "not found", head);
    };
    match source.view(&request) {
        Ok(view) => json_response(StatusCode::OK, view, head),
        Err(ViewSourceError::MissingGraph) => error_response(
            StatusCode::NOT_FOUND,
            "missing_graph",
            "graph snapshot not found",
            head,
        ),
        Err(ViewSourceError::InvalidGraph) => error_response(
            StatusCode::BAD_REQUEST,
            "invalid_graph",
            "graph snapshot is invalid",
            head,
        ),
        Err(ViewSourceError::UnknownAperture) => error_response(
            StatusCode::BAD_REQUEST,
            "unknown_aperture",
            "aperture is unknown",
            head,
        ),
        Err(ViewSourceError::InvalidView) => error_response(
            StatusCode::BAD_REQUEST,
            "invalid_view",
            "view request is invalid",
            head,
        ),
        Err(ViewSourceError::Unavailable) => error_response(
            StatusCode::SERVICE_UNAVAILABLE,
            "view_unavailable",
            "view is unavailable",
            head,
        ),
    }
}

async fn get_status(
    State(state): State<ApiState>,
    Extension(query): Extension<RawQuery>,
) -> Response {
    match parse_top(&query) {
        Ok(top) => match state.source.status(top) {
            Ok(status) => json_response(StatusCode::OK, status, false),
            Err(_) => error_response(
                StatusCode::SERVICE_UNAVAILABLE,
                "status_unavailable",
                "status is unavailable",
                false,
            ),
        },
        Err(error) => error_response(error.status, error.code, &error.message, false),
    }
}

async fn head_status(
    State(state): State<ApiState>,
    Extension(query): Extension<RawQuery>,
) -> Response {
    match parse_top(&query) {
        Ok(top) => match state.source.status(top) {
            Ok(status) => json_response(StatusCode::OK, status, true),
            Err(_) => error_response(
                StatusCode::SERVICE_UNAVAILABLE,
                "status_unavailable",
                "status is unavailable",
                true,
            ),
        },
        Err(error) => error_response(error.status, error.code, &error.message, true),
    }
}

async fn get_apertures(
    State(state): State<ApiState>,
    Extension(query): Extension<RawQuery>,
) -> Response {
    match validate_empty_query(&query) {
        Ok(()) => match state.aperture_source.as_ref() {
            Some(source) => match source.apertures() {
                Ok(apertures) => json_response(StatusCode::OK, apertures, false),
                Err(_) => apertures_unavailable(false),
            },
            None => apertures_unavailable(false),
        },
        Err(error) => error_response(error.status, error.code, &error.message, false),
    }
}

async fn head_apertures(
    State(state): State<ApiState>,
    Extension(query): Extension<RawQuery>,
) -> Response {
    match validate_empty_query(&query) {
        Ok(()) => match state.aperture_source.as_ref() {
            Some(source) => match source.apertures() {
                Ok(apertures) => json_response(StatusCode::OK, apertures, true),
                Err(_) => apertures_unavailable(true),
            },
            None => apertures_unavailable(true),
        },
        Err(error) => error_response(error.status, error.code, &error.message, true),
    }
}

fn apertures_unavailable(head: bool) -> Response {
    error_response(
        StatusCode::SERVICE_UNAVAILABLE,
        "apertures_unavailable",
        "apertures are unavailable",
        head,
    )
}

async fn get_resources(
    State(state): State<ApiState>,
    Extension(query): Extension<RawQuery>,
) -> Response {
    match validate_empty_query(&query) {
        Ok(()) => match state.resource_source.as_ref() {
            Some(source) => match source.resources() {
                Ok(resources) => json_response(StatusCode::OK, resources, false),
                Err(_) => resources_unavailable(false),
            },
            None => resources_unavailable(false),
        },
        Err(error) => error_response(error.status, error.code, &error.message, false),
    }
}

async fn head_resources(
    State(state): State<ApiState>,
    Extension(query): Extension<RawQuery>,
) -> Response {
    match validate_empty_query(&query) {
        Ok(()) => match state.resource_source.as_ref() {
            Some(source) => match source.resources() {
                Ok(resources) => json_response(StatusCode::OK, resources, true),
                Err(_) => resources_unavailable(true),
            },
            None => resources_unavailable(true),
        },
        Err(error) => error_response(error.status, error.code, &error.message, true),
    }
}

const MAX_PROJECT_LIMIT: usize = 100;

async fn get_projects(
    State(state): State<ApiState>,
    Extension(query): Extension<RawQuery>,
    Extension(auth): Extension<AuthContext>,
) -> Response {
    projects_response(state, query, auth, false)
}

async fn head_projects(
    State(state): State<ApiState>,
    Extension(query): Extension<RawQuery>,
    Extension(auth): Extension<AuthContext>,
) -> Response {
    projects_response(state, query, auth, true)
}

fn projects_response(state: ApiState, query: RawQuery, auth: AuthContext, head: bool) -> Response {
    let request = match parse_project_query(&query) {
        Ok(request) => request,
        Err(error) => return error_response(error.status, error.code, &error.message, head),
    };
    let signed_in = matches!(
        auth.outcome,
        AuthOutcome::SystemToken | AuthOutcome::SystemOidc | AuthOutcome::NonSystemOidc
    );
    let Some(access) = auth.project_access else {
        return error_response(
            StatusCode::FORBIDDEN,
            "forbidden",
            "project access required",
            head,
        );
    };
    if let Some(project_id) = request.project_id.as_deref() {
        if access.authorize(project_id).is_err() {
            return error_response(
                StatusCode::FORBIDDEN,
                "forbidden",
                "project access required",
                head,
            );
        }
    }
    let visible_project_ids =
        (!access.all_registered).then(|| access.roles.keys().cloned().collect::<Vec<_>>());
    let query = ProjectQuery {
        project_id: request.project_id,
        visible_project_ids,
        limit: request.limit,
    };
    let source = state
        .project_source
        .expect("project route has an injected source");
    match source.projects(&query) {
        Ok(mut payload) => match payload.as_object_mut() {
            Some(object) => {
                object.insert(
                    "local_writes".into(),
                    Value::Bool(source.local_writes_enabled() && signed_in),
                );
                json_response(StatusCode::OK, payload, head)
            }
            None => error_response(
                StatusCode::SERVICE_UNAVAILABLE,
                "projects_unavailable",
                "projects are unavailable",
                head,
            ),
        },
        Err(_) => error_response(
            StatusCode::SERVICE_UNAVAILABLE,
            "projects_unavailable",
            "projects are unavailable",
            head,
        ),
    }
}

struct ParsedProjectQuery {
    project_id: Option<String>,
    limit: usize,
}

fn parse_project_query(query: &RawQuery) -> Result<ParsedProjectQuery, QueryError> {
    let unknown = query
        .0
        .keys()
        .filter(|key| !["project_id", "limit", "token"].contains(&key.as_str()))
        .cloned()
        .collect::<Vec<_>>();
    if !unknown.is_empty() {
        return Err(query_error(
            StatusCode::BAD_REQUEST,
            "unsupported_parameter",
            format!("unsupported query parameter(s): {}", unknown.join(", ")),
        ));
    }
    let project_id = query
        .0
        .get("project_id")
        .filter(|value| !value.is_empty())
        .cloned();
    if let Some(value) = project_id.as_deref() {
        let bytes = value.as_bytes();
        if bytes.len() > 128
            || bytes.is_empty()
            || !bytes[0].is_ascii_alphanumeric()
            || !bytes
                .iter()
                .all(|byte| byte.is_ascii_alphanumeric() || b"_.:-".contains(byte))
        {
            return Err(query_error(
                StatusCode::BAD_REQUEST,
                "invalid_parameter",
                "project_id has an invalid value".to_owned(),
            ));
        }
    }
    let limit = match query.0.get("limit").filter(|value| !value.is_empty()) {
        None => MAX_PROJECT_LIMIT,
        Some(value) if value.is_ascii() && value.bytes().all(|byte| byte.is_ascii_digit()) => {
            let parsed = value.parse::<usize>().unwrap_or(usize::MAX);
            if !(1..=MAX_PROJECT_LIMIT).contains(&parsed) {
                return Err(query_error(
                    StatusCode::BAD_REQUEST,
                    "invalid_parameter",
                    format!("limit must be between 1 and {MAX_PROJECT_LIMIT}"),
                ));
            }
            parsed
        }
        Some(_) => {
            return Err(query_error(
                StatusCode::BAD_REQUEST,
                "invalid_parameter",
                "limit must be an integer".to_owned(),
            ));
        }
    };
    Ok(ParsedProjectQuery { project_id, limit })
}

fn resources_unavailable(head: bool) -> Response {
    error_response(
        StatusCode::SERVICE_UNAVAILABLE,
        "resources_unavailable",
        "resources are unavailable",
        head,
    )
}

async fn method_not_allowed() -> Response {
    let mut response = error_response(
        StatusCode::METHOD_NOT_ALLOWED,
        "method_not_allowed",
        "method not allowed",
        false,
    );
    response
        .headers_mut()
        .insert(header::ALLOW, HeaderValue::from_static("GET, HEAD"));
    response
}

struct QueryError {
    status: StatusCode,
    code: &'static str,
    message: String,
}

#[derive(Clone)]
struct RawQuery(BTreeMap<String, String>);

fn parse_query(raw_query: Option<&str>) -> Result<RawQuery, QueryError> {
    let Some(raw) = raw_query.filter(|raw| !raw.is_empty()) else {
        return Ok(RawQuery(BTreeMap::new()));
    };
    if raw.len() > MAX_QUERY_BYTES {
        return Err(query_error(
            StatusCode::URI_TOO_LONG,
            "query_too_large",
            format!("query string exceeds {MAX_QUERY_BYTES} bytes"),
        ));
    }
    if raw.split('&').count() > MAX_QUERY_PARAMS {
        return Err(query_error(
            StatusCode::BAD_REQUEST,
            "too_many_parameters",
            format!("query string has more than {MAX_QUERY_PARAMS} parameters"),
        ));
    }

    let mut params = BTreeMap::new();
    for (key, value) in form_urlencoded::parse(raw.as_bytes()) {
        if key.is_empty() || key.chars().count() > MAX_PARAM_KEY {
            return Err(query_error(
                StatusCode::BAD_REQUEST,
                "invalid_parameter",
                "query parameter name is empty or too long".to_owned(),
            ));
        }
        if value.chars().count() > MAX_PARAM_VALUE {
            return Err(query_error(
                StatusCode::BAD_REQUEST,
                "invalid_parameter",
                format!("query parameter {key:?} is too long"),
            ));
        }
        if params.contains_key(key.as_ref()) {
            return Err(query_error(
                StatusCode::BAD_REQUEST,
                "duplicate_parameter",
                format!("query parameter {key:?} is repeated"),
            ));
        }
        params.insert(key.into_owned(), value.into_owned());
    }
    Ok(RawQuery(params))
}

fn parse_top(query: &RawQuery) -> Result<usize, QueryError> {
    let unknown = query
        .0
        .keys()
        .filter(|key| key.as_str() != "top" && key.as_str() != "token")
        .cloned()
        .collect::<Vec<_>>();
    if !unknown.is_empty() {
        return Err(query_error(
            StatusCode::BAD_REQUEST,
            "unsupported_parameter",
            format!("unsupported query parameter(s): {}", unknown.join(", ")),
        ));
    }
    let Some(value) = query.0.get("top").filter(|value| !value.is_empty()) else {
        return Ok(DEFAULT_TOP);
    };
    if !value.is_ascii() || !value.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(query_error(
            StatusCode::BAD_REQUEST,
            "invalid_parameter",
            "top must be an integer".to_owned(),
        ));
    }
    let parsed = value.parse::<usize>().map_err(|_| {
        query_error(
            StatusCode::BAD_REQUEST,
            "invalid_parameter",
            "top must be between 0 and 50".to_owned(),
        )
    })?;
    if parsed > MAX_TOP {
        return Err(query_error(
            StatusCode::BAD_REQUEST,
            "invalid_parameter",
            "top must be between 0 and 50".to_owned(),
        ));
    }
    Ok(parsed)
}

fn validate_empty_query(query: &RawQuery) -> Result<(), QueryError> {
    let unknown = query
        .0
        .keys()
        .filter(|key| key.as_str() != "token")
        .cloned()
        .collect::<Vec<_>>();
    if unknown.is_empty() {
        Ok(())
    } else {
        Err(query_error(
            StatusCode::BAD_REQUEST,
            "unsupported_parameter",
            format!("unsupported query parameter(s): {}", unknown.join(", ")),
        ))
    }
}

fn parse_view_request(query: &RawQuery) -> Result<ViewRequest, QueryError> {
    let unknown = query
        .0
        .keys()
        .filter(|key| !["aperture", "depth", "node", "token"].contains(&key.as_str()))
        .cloned()
        .collect::<Vec<_>>();
    if !unknown.is_empty() {
        return Err(query_error(
            StatusCode::BAD_REQUEST,
            "unsupported_parameter",
            format!("unsupported query parameter(s): {}", unknown.join(", ")),
        ));
    }
    let aperture = query
        .0
        .get("aperture")
        .filter(|value| !value.is_empty())
        .map(String::as_str)
        .unwrap_or("architecture");
    let aperture_bytes = aperture.as_bytes();
    let aperture_valid = !aperture_bytes.is_empty()
        && aperture_bytes.len() <= 64
        && (aperture_bytes[0].is_ascii_alphanumeric() || aperture_bytes[0] == b'_')
        && aperture_bytes[1..]
            .iter()
            .all(|byte| byte.is_ascii_alphanumeric() || matches!(*byte, b'_' | b'-'));
    if !aperture_valid {
        return Err(query_error(
            StatusCode::BAD_REQUEST,
            "invalid_parameter",
            "aperture has an invalid value".to_owned(),
        ));
    }
    let depth = match query.0.get("depth").filter(|value| !value.is_empty()) {
        None => None,
        Some(value) if !value.is_ascii() || !value.bytes().all(|byte| byte.is_ascii_digit()) => {
            return Err(query_error(
                StatusCode::BAD_REQUEST,
                "invalid_parameter",
                "depth must be an integer >= 0".to_owned(),
            ));
        }
        Some(value) => {
            let depth = value.parse::<usize>().unwrap_or(usize::MAX);
            if depth > 32 {
                return Err(query_error(
                    StatusCode::BAD_REQUEST,
                    "invalid_parameter",
                    "depth must be <= 32".to_owned(),
                ));
            }
            Some(depth)
        }
    };
    let node = query
        .0
        .get("node")
        .filter(|value| !value.is_empty())
        .cloned();
    Ok(ViewRequest {
        aperture: aperture.to_owned(),
        depth,
        node,
    })
}

fn query_error(status: StatusCode, code: &'static str, message: String) -> QueryError {
    QueryError {
        status,
        code,
        message,
    }
}

fn json_response(status: StatusCode, payload: Value, head: bool) -> Response {
    let bytes = serde_json::to_vec(&payload).unwrap_or_default();
    let length = bytes.len().to_string();
    let mut response = Response::new(if head {
        Body::empty()
    } else {
        Body::from(bytes)
    });
    *response.status_mut() = status;
    let headers = response.headers_mut();
    headers.insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("application/json; charset=utf-8"),
    );
    headers.insert(
        header::CONTENT_LENGTH,
        HeaderValue::from_str(&length).unwrap(),
    );
    headers.insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    headers.insert(
        header::X_CONTENT_TYPE_OPTIONS,
        HeaderValue::from_static("nosniff"),
    );
    headers.insert(header::X_FRAME_OPTIONS, HeaderValue::from_static("DENY"));
    headers.insert(
        header::REFERRER_POLICY,
        HeaderValue::from_static("no-referrer"),
    );
    headers.insert(
        header::HeaderName::from_static("cross-origin-resource-policy"),
        HeaderValue::from_static("same-origin"),
    );
    headers.insert(
        header::HeaderName::from_static("x-ozagia-workflow-mutation"),
        HeaderValue::from_static("reviewed-local-project-workflow"),
    );
    headers.insert(
        header::CONTENT_SECURITY_POLICY,
        HeaderValue::from_static(CONSOLE_CSP),
    );
    headers.insert(
        header::HeaderName::from_static("permissions-policy"),
        HeaderValue::from_static("camera=(), microphone=(), geolocation=()"),
    );
    response
}

fn error_response(status: StatusCode, code: &str, message: &str, head: bool) -> Response {
    json_response(
        status,
        json!({"ok": false, "error": {"code": code, "message": message}}),
        head,
    )
}
