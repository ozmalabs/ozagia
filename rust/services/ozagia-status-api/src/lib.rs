//! Isolated Axum binding for the read-only `/api/status` route boundary.
//!
//! The host must provide a trusted authenticator and the actual status source.
//! This crate does not parse credentials itself, create identity from headers,
//! compose repository status, persist state, or dispatch operations.

use std::{collections::BTreeMap, sync::Arc};

use axum::{
    body::Body,
    extract::{Extension, State},
    http::{header, HeaderMap, HeaderValue, Request, StatusCode, Uri},
    middleware::{self, Next},
    response::Response,
    routing::get,
    Router,
};
use serde_json::{json, Value};

pub const DEFAULT_TOP: usize = 10;
pub const MAX_TOP: usize = 50;
const MAX_QUERY_BYTES: usize = 4096;
const MAX_QUERY_PARAMS: usize = 32;
const MAX_PARAM_KEY: usize = 64;
const MAX_PARAM_VALUE: usize = 1024;
const CONSOLE_CSP: &str = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";

/// Authentication result emitted by the host after validating headers,
/// cookies, and any supported query credential.
#[derive(Clone, Copy, Eq, PartialEq)]
pub enum AuthOutcome {
    Anonymous,
    OidcSignInRequired,
    SystemToken,
    SystemOidc,
    NonSystemOidc,
}

pub trait Authenticator: Send + Sync + 'static {
    fn authenticate(&self, headers: &HeaderMap, uri: &Uri) -> AuthOutcome;
}

pub trait StatusSource: Send + Sync + 'static {
    fn status(&self, top: usize) -> Result<Value, StatusSourceError>;
}

pub trait ApertureSource: Send + Sync + 'static {
    fn apertures(&self) -> Result<Value, ApertureSourceError>;
}

pub trait ResourceSource: Send + Sync + 'static {
    fn resources(&self) -> Result<Value, ResourceSourceError>;
}

#[derive(Clone, Copy, Eq, PartialEq)]
pub struct StatusSourceError;

#[derive(Clone, Copy, Eq, PartialEq)]
pub struct ApertureSourceError;

#[derive(Clone, Copy, Eq, PartialEq)]
pub struct ResourceSourceError;

#[derive(Default)]
pub struct OptionalReadSources {
    pub apertures: Option<Arc<dyn ApertureSource>>,
    pub resources: Option<Arc<dyn ResourceSource>>,
}

#[derive(Clone)]
struct ApiState {
    authenticator: Arc<dyn Authenticator>,
    source: Arc<dyn StatusSource>,
    aperture_source: Option<Arc<dyn ApertureSource>>,
    resource_source: Option<Arc<dyn ResourceSource>>,
}

/// Build a single-route router over explicitly supplied trusted boundaries.
pub fn router(authenticator: Arc<dyn Authenticator>, source: Arc<dyn StatusSource>) -> Router {
    build_router(authenticator, source, None, None)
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
    )
}

fn build_router(
    authenticator: Arc<dyn Authenticator>,
    source: Arc<dyn StatusSource>,
    aperture_source: Option<Arc<dyn ApertureSource>>,
    resource_source: Option<Arc<dyn ResourceSource>>,
) -> Router {
    let state = ApiState {
        authenticator,
        source,
        aperture_source,
        resource_source,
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
        .authenticate(request.headers(), request.uri());
    request.extensions_mut().insert(query);
    match authentication {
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
        AuthOutcome::NonSystemOidc => error_response(
            StatusCode::FORBIDDEN,
            "forbidden",
            "system access required",
            head,
        ),
        AuthOutcome::SystemToken | AuthOutcome::SystemOidc => next.run(request).await,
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
