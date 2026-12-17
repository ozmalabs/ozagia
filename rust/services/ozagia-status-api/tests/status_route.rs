use std::sync::{
    atomic::{AtomicBool, AtomicUsize, Ordering},
    Arc, Mutex,
};

use axum::{
    body::Body,
    http::{header, HeaderMap, Method, Request, StatusCode, Uri},
};
use http_body_util::BodyExt;
use ozagia_status_api::project_access::ProjectRole;
use ozagia_status_api::{
    router, router_with_apertures, router_with_filesystem_view, router_with_projects,
    router_with_read_sources, router_with_resources, router_with_view, ApertureSource,
    ApertureSourceError, AuthContext, AuthOutcome, Authenticator, FilesystemApertureSource,
    OptionalReadSources, ProjectQuery, ProjectSource, ProjectSourceError, ReportViewSource,
    ResourceSource, ResourceSourceError, StatusSource, StatusSourceError, ViewRequest, ViewSource,
    ViewSourceError,
};
use serde_json::{json, Value};
use tower::ServiceExt;

struct FakeAuth;

impl Authenticator for FakeAuth {
    fn authenticate(&self, headers: &HeaderMap, uri: &Uri) -> AuthOutcome {
        match headers
            .get("x-fixture-identity")
            .and_then(|v| v.to_str().ok())
        {
            Some("system-token") => AuthOutcome::SystemToken,
            Some("system-oidc") => AuthOutcome::SystemOidc,
            Some("user-oidc") => AuthOutcome::NonSystemOidc,
            Some("public-read-only") => AuthOutcome::PublicReadOnly,
            Some("signed-out-oidc") => AuthOutcome::OidcSignInRequired,
            _ if uri
                .query()
                .map(|query| query.contains("token=fixture-token"))
                .unwrap_or(false) =>
            {
                AuthOutcome::SystemToken
            }
            _ => AuthOutcome::Anonymous,
        }
    }
}

#[derive(Default)]
struct FakeStatus {
    calls: AtomicUsize,
    fail: AtomicBool,
    tops: Mutex<Vec<usize>>,
}

impl StatusSource for FakeStatus {
    fn status(&self, top: usize) -> Result<Value, StatusSourceError> {
        self.calls.fetch_add(1, Ordering::SeqCst);
        self.tops.lock().unwrap().push(top);
        if self.fail.load(Ordering::SeqCst) {
            Err(StatusSourceError)
        } else {
            Ok(json!({"schema": 1, "ok": true, "top": top}))
        }
    }
}

#[derive(Default)]
struct FakeApertures {
    calls: AtomicUsize,
    fail: AtomicBool,
}

impl ApertureSource for FakeApertures {
    fn apertures(&self) -> Result<Value, ApertureSourceError> {
        self.calls.fetch_add(1, Ordering::SeqCst);
        if self.fail.load(Ordering::SeqCst) {
            Err(ApertureSourceError)
        } else {
            Ok(json!({"architecture": {"id": "architecture", "title": "Architecture"}}))
        }
    }
}

#[derive(Default)]
struct FakeResources {
    calls: AtomicUsize,
    fail: AtomicBool,
}

#[derive(Default)]
struct FakeProjects {
    calls: AtomicUsize,
    queries: Mutex<Vec<ProjectQuery>>,
    fail: AtomicBool,
    writes_enabled: AtomicBool,
}

impl ProjectSource for FakeProjects {
    fn projects(&self, query: &ProjectQuery) -> Result<Value, ProjectSourceError> {
        self.calls.fetch_add(1, Ordering::SeqCst);
        self.queries.lock().unwrap().push(query.clone());
        if self.fail.load(Ordering::SeqCst) {
            Err(ProjectSourceError)
        } else {
            Ok(json!({"schema": "ozagia.projects.v1", "project_id": query.project_id}))
        }
    }

    fn local_writes_enabled(&self) -> bool {
        self.writes_enabled.load(Ordering::SeqCst)
    }
}

struct ProjectAuth {
    access: Option<ozagia_status_api::project_access::ProjectAccess>,
}

impl Authenticator for ProjectAuth {
    fn authenticate(&self, headers: &HeaderMap, uri: &Uri) -> AuthOutcome {
        FakeAuth.authenticate(headers, uri)
    }

    fn authenticate_context(&self, headers: &HeaderMap, uri: &Uri) -> AuthContext {
        AuthContext {
            outcome: self.authenticate(headers, uri),
            project_access: self.access.clone(),
        }
    }
}

#[derive(Default)]
struct FakeView {
    calls: AtomicUsize,
    requests: Mutex<Vec<ViewRequest>>,
    fail: Mutex<Option<ViewSourceError>>,
}

struct Catalog(Value);

impl ApertureSource for Catalog {
    fn apertures(&self) -> Result<Value, ApertureSourceError> {
        Ok(self.0.clone())
    }
}

struct PrivateTree(std::path::PathBuf);

impl PrivateTree {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = std::path::PathBuf::from("/applications/data/projects/ozmadev").join(format!(
            ".ozagia-view-test-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::SeqCst)
        ));
        std::fs::create_dir(&path).unwrap();
        Self(path)
    }
}

impl Drop for PrivateTree {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

impl ViewSource for FakeView {
    fn view(&self, request: &ViewRequest) -> Result<Value, ViewSourceError> {
        self.calls.fetch_add(1, Ordering::SeqCst);
        self.requests.lock().unwrap().push(request.clone());
        if let Some(error) = *self.fail.lock().unwrap() {
            Err(error)
        } else {
            Ok(json!({
                "schema": 1,
                "aperture": request.aperture,
                "depth": request.depth,
                "node": request.node
            }))
        }
    }
}

impl ResourceSource for FakeResources {
    fn resources(&self) -> Result<Value, ResourceSourceError> {
        self.calls.fetch_add(1, Ordering::SeqCst);
        if self.fail.load(Ordering::SeqCst) {
            Err(ResourceSourceError)
        } else {
            Ok(json!({"schema": 1, "host": {"memory_total_mb": 8192}, "disks": []}))
        }
    }
}

fn app(source: Arc<FakeStatus>) -> axum::Router {
    router(Arc::new(FakeAuth), source)
}

fn app_with_apertures(source: Arc<FakeApertures>) -> axum::Router {
    router_with_apertures(Arc::new(FakeAuth), Arc::new(FakeStatus::default()), source)
}

fn app_with_resources(source: Arc<FakeResources>) -> axum::Router {
    router_with_resources(Arc::new(FakeAuth), Arc::new(FakeStatus::default()), source)
}

fn app_with_view(source: Arc<FakeView>) -> axum::Router {
    router_with_view(Arc::new(FakeAuth), Arc::new(FakeStatus::default()), source)
}

async fn request(
    app: axum::Router,
    method: Method,
    uri: &str,
    identity: Option<&str>,
) -> axum::response::Response {
    let mut request = Request::builder().method(method).uri(uri);
    if let Some(identity) = identity {
        request = request.header("x-fixture-identity", identity);
    }
    app.oneshot(request.body(Body::empty()).unwrap())
        .await
        .unwrap()
}

#[test]
fn filesystem_aperture_source_loads_bounded_overrides_without_following_links() {
    let tree = PrivateTree::new();
    let source = FilesystemApertureSource::new(tree.0.clone());
    let builtins = source.apertures().unwrap();
    assert_eq!(builtins.as_object().unwrap().len(), 5);

    std::fs::create_dir_all(tree.0.join("ozagia/apertures")).unwrap();
    std::fs::write(
        tree.0.join("ozagia/apertures/architecture.toml"),
        "title = 'Local architecture'\n[limits]\nmax_nodes = 17\n",
    )
    .unwrap();
    let catalog = source.apertures().unwrap();
    assert_eq!(catalog["architecture"]["title"], "Local architecture");
    assert_eq!(catalog["architecture"]["limits"]["max_nodes"], 17);
    assert_eq!(catalog["architecture"]["limits"]["max_edges"], 1200);

    #[cfg(unix)]
    {
        use std::os::unix::fs::symlink;
        let outside = tree.0.join("outside.toml");
        std::fs::write(&outside, "id='external'\ntitle='External'").unwrap();
        symlink(&outside, tree.0.join("ozagia/apertures/external.toml")).unwrap();
        assert!(source.apertures().is_err());
    }
}

#[tokio::test]
async fn filesystem_view_router_shares_catalog_and_projects_for_authorized_reader() {
    let fixture: Value =
        serde_json::from_str(include_str!("../fixtures/view-route-case.v1.json")).unwrap();
    let case = &fixture["cases"][0];
    let tree = PrivateTree::new();
    std::fs::create_dir_all(tree.0.join("ozagia/apertures")).unwrap();
    std::fs::create_dir_all(tree.0.join(".ozagia")).unwrap();
    std::fs::write(
        tree.0.join("ozagia/apertures/projection.toml"),
        "id='projection'\ntitle='Projection'\n[resolves]\nnodes=['Repo','File','Claim']\nedges=['contains','supports']\n[limits]\nmax_nodes=2\nmax_edges=1\ntruncate='degree'\n",
    )
    .unwrap();
    std::fs::write(tree.0.join(".ozagia/graph.json"), case["graph"].to_string()).unwrap();
    let app = router_with_filesystem_view(
        Arc::new(FakeAuth),
        Arc::new(FakeStatus::default()),
        tree.0.clone(),
        None,
        "graph.json".into(),
        1024 * 1024,
    );

    let view_response = request(
        app.clone(),
        Method::GET,
        "/api/view?aperture=projection",
        Some("user-oidc"),
    )
    .await;
    assert_eq!(view_response.status(), StatusCode::OK);
    let view: Value = serde_json::from_slice(&body(view_response).await).unwrap();
    let graph_path = tree.0.join(".ozagia/graph.json");
    let mut expected = case["expected"].clone();
    let mut sources = vec![
        graph_path.to_string_lossy().into_owned(),
        "a-index".to_owned(),
        "z-index".to_owned(),
    ];
    sources.sort();
    expected["provenance"]["sources"] = json!(sources);
    assert_eq!(view, expected);

    let catalog_response = request(app, Method::GET, "/api/apertures", Some("system-token")).await;
    assert_eq!(catalog_response.status(), StatusCode::OK);
    let catalog: Value = serde_json::from_slice(&body(catalog_response).await).unwrap();
    assert_eq!(catalog["projection"]["title"], "Projection");
}

async fn body(response: axum::response::Response) -> Vec<u8> {
    response
        .into_body()
        .collect()
        .await
        .unwrap()
        .to_bytes()
        .to_vec()
}

#[tokio::test]
async fn get_and_head_preserve_status_payload_and_default_top() {
    let source = Arc::new(FakeStatus::default());
    let response = request(
        app(source.clone()),
        Method::GET,
        "/api/status",
        Some("system-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(
        response.headers()[header::CONTENT_TYPE],
        "application/json; charset=utf-8"
    );
    assert_eq!(response.headers()[header::CACHE_CONTROL], "no-store");
    assert_eq!(
        response.headers()[header::X_CONTENT_TYPE_OPTIONS],
        "nosniff"
    );
    assert_eq!(response.headers()[header::X_FRAME_OPTIONS], "DENY");
    assert_eq!(response.headers()[header::REFERRER_POLICY], "no-referrer");
    assert_eq!(
        response.headers()["cross-origin-resource-policy"],
        "same-origin"
    );
    assert_eq!(
        response.headers()["x-ozagia-workflow-mutation"],
        "reviewed-local-project-workflow"
    );
    assert_eq!(
        response.headers()[header::CONTENT_SECURITY_POLICY],
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    );
    let payload: Value = serde_json::from_slice(&body(response).await).unwrap();
    assert_eq!(payload, json!({"schema": 1, "ok": true, "top": 10}));

    let response = request(
        app(source.clone()),
        Method::GET,
        "/api/status?top=7",
        Some("system-oidc"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(
        serde_json::from_slice::<Value>(&body(response).await).unwrap()["top"],
        7
    );

    let response = request(
        app(source.clone()),
        Method::HEAD,
        "/api/status?top=0",
        Some("system-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(response.headers()[header::CONTENT_LENGTH], "30");
    assert!(body(response).await.is_empty());
    assert_eq!(source.tops.lock().unwrap().as_slice(), &[10, 7, 0]);

    let response = request(
        app(source.clone()),
        Method::GET,
        "/api/status?token=fixture-token&top=3",
        None,
    )
    .await;
    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(
        serde_json::from_slice::<Value>(&body(response).await).unwrap()["top"],
        3
    );
}

#[tokio::test]
async fn head_error_responses_are_bodyless_and_keep_representation_length() {
    let source = Arc::new(FakeStatus::default());
    let app = app(source.clone());
    let get = request(
        app.clone(),
        Method::GET,
        "/api/status?top=bad",
        Some("system-token"),
    )
    .await;
    let expected_len = body(get).await.len().to_string();
    let head = request(
        app.clone(),
        Method::HEAD,
        "/api/status?top=bad",
        Some("system-token"),
    )
    .await;
    assert_eq!(head.status(), StatusCode::BAD_REQUEST);
    assert_eq!(head.headers()[header::CONTENT_LENGTH], expected_len);
    assert!(body(head).await.is_empty());

    let unauthenticated = request(app, Method::HEAD, "/api/status", None).await;
    assert_eq!(unauthenticated.status(), StatusCode::UNAUTHORIZED);
    assert!(body(unauthenticated).await.is_empty());
}

#[tokio::test]
async fn authentication_and_system_authorization_precede_status_source() {
    let source = Arc::new(FakeStatus::default());
    let response = request(app(source.clone()), Method::GET, "/api/status", None).await;
    assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
    assert_eq!(
        serde_json::from_slice::<Value>(&body(response).await).unwrap()["error"]["code"],
        "unauthorized"
    );

    let response = request(
        app(source.clone()),
        Method::GET,
        "/api/status",
        Some("user-oidc"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::FORBIDDEN);
    assert_eq!(source.calls.load(Ordering::SeqCst), 0);

    let response = request(
        app(source.clone()),
        Method::GET,
        "/api/status",
        Some("signed-out-oidc"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
    assert_eq!(
        serde_json::from_slice::<Value>(&body(response).await).unwrap()["error"]["code"],
        "signin_required"
    );
}

#[tokio::test]
async fn unknown_duplicate_invalid_and_out_of_range_queries_fail_closed() {
    let source = Arc::new(FakeStatus::default());
    for (query, expected) in [
        ("?path=/tmp", "unsupported_parameter"),
        ("?top=1&top=2", "duplicate_parameter"),
        ("?top=abc", "invalid_parameter"),
        ("?top=51", "invalid_parameter"),
        ("?top=", ""),
    ] {
        let response = request(
            app(source.clone()),
            Method::GET,
            &format!("/api/status{query}"),
            Some("system-token"),
        )
        .await;
        if expected.is_empty() {
            assert_eq!(response.status(), StatusCode::OK);
            continue;
        }
        assert_eq!(response.status(), StatusCode::BAD_REQUEST, "{query}");
        let payload: Value = serde_json::from_slice(&body(response).await).unwrap();
        assert_eq!(payload["error"]["code"], expected);
    }
    assert_eq!(source.calls.load(Ordering::SeqCst), 1);
}

#[tokio::test]
async fn wrong_methods_never_call_source_and_advertise_get_head() {
    let source = Arc::new(FakeStatus::default());
    for method in [Method::POST, Method::OPTIONS] {
        let response = request(
            app(source.clone()),
            method.clone(),
            "/api/status",
            Some("system-token"),
        )
        .await;
        assert_eq!(response.status(), StatusCode::METHOD_NOT_ALLOWED);
        assert_eq!(response.headers()[header::ALLOW], "GET, HEAD");
        assert_eq!(
            serde_json::from_slice::<Value>(&body(response).await).unwrap()["error"]["code"],
            "method_not_allowed"
        );
    }
    assert_eq!(source.calls.load(Ordering::SeqCst), 0);
}

#[tokio::test]
async fn query_size_and_parameter_count_match_console_limits() {
    let source = Arc::new(FakeStatus::default());
    let long_query = format!("/api/status?{}", "x".repeat(4097));
    let response = request(
        app(source.clone()),
        Method::GET,
        &long_query,
        Some("system-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::URI_TOO_LONG);
    assert_eq!(
        serde_json::from_slice::<Value>(&body(response).await).unwrap()["error"]["code"],
        "query_too_large"
    );

    let many = (0..33)
        .map(|index| format!("p{index}=1"))
        .collect::<Vec<_>>()
        .join("&");
    let response = request(
        app(source.clone()),
        Method::GET,
        &format!("/api/status?{many}"),
        Some("system-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    assert_eq!(
        serde_json::from_slice::<Value>(&body(response).await).unwrap()["error"]["code"],
        "too_many_parameters"
    );
    assert_eq!(source.calls.load(Ordering::SeqCst), 0);
}

#[tokio::test]
async fn provider_failure_is_unavailable_and_never_claims_a_status() {
    let source = Arc::new(FakeStatus::default());
    source.fail.store(true, Ordering::SeqCst);
    let response = request(
        app(source),
        Method::GET,
        "/api/status",
        Some("system-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(
        serde_json::from_slice::<Value>(&body(response).await).unwrap()["error"]["code"],
        "status_unavailable"
    );
}

#[tokio::test]
async fn apertures_route_is_authenticated_read_only_and_has_an_empty_query_contract() {
    let source = Arc::new(FakeApertures::default());
    let app = app_with_apertures(source.clone());

    let denied = request(app.clone(), Method::GET, "/api/apertures", None).await;
    assert_eq!(denied.status(), StatusCode::UNAUTHORIZED);
    assert_eq!(source.calls.load(Ordering::SeqCst), 0);

    let denied_role = request(
        app.clone(),
        Method::GET,
        "/api/apertures",
        Some("user-oidc"),
    )
    .await;
    assert_eq!(denied_role.status(), StatusCode::FORBIDDEN);
    assert_eq!(source.calls.load(Ordering::SeqCst), 0);

    let response = request(
        app.clone(),
        Method::GET,
        "/api/apertures?token=fixture-token",
        None,
    )
    .await;
    assert_eq!(response.status(), StatusCode::OK);
    let payload: Value = serde_json::from_slice(&body(response).await).unwrap();
    assert_eq!(payload["architecture"]["title"], "Architecture");

    let expected_length = request(
        app.clone(),
        Method::GET,
        "/api/apertures",
        Some("system-token"),
    )
    .await;
    let expected_length = body(expected_length).await.len().to_string();
    let head = request(
        app.clone(),
        Method::HEAD,
        "/api/apertures",
        Some("system-token"),
    )
    .await;
    assert_eq!(head.status(), StatusCode::OK);
    assert_eq!(head.headers()[header::CONTENT_LENGTH], expected_length);
    assert!(body(head).await.is_empty());

    for method in [Method::POST, Method::OPTIONS] {
        let response = request(app.clone(), method, "/api/apertures", Some("system-token")).await;
        assert_eq!(response.status(), StatusCode::METHOD_NOT_ALLOWED);
        assert_eq!(response.headers()[header::ALLOW], "GET, HEAD");
    }

    let response = request(
        app.clone(),
        Method::GET,
        "/api/apertures?top=3",
        Some("system-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    assert_eq!(
        serde_json::from_slice::<Value>(&body(response).await).unwrap()["error"]["code"],
        "unsupported_parameter"
    );
    assert_eq!(source.calls.load(Ordering::SeqCst), 3);
}

#[tokio::test]
async fn apertures_source_failure_is_unavailable_and_does_not_claim_a_catalog() {
    let source = Arc::new(FakeApertures::default());
    source.fail.store(true, Ordering::SeqCst);
    let response = request(
        app_with_apertures(source.clone()),
        Method::GET,
        "/api/apertures",
        Some("system-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(
        serde_json::from_slice::<Value>(&body(response).await).unwrap()["error"]["code"],
        "apertures_unavailable"
    );
    assert_eq!(source.calls.load(Ordering::SeqCst), 1);
}

#[tokio::test]
async fn resources_route_is_authenticated_read_only_and_has_an_empty_query_contract() {
    let source = Arc::new(FakeResources::default());
    let app = app_with_resources(source.clone());

    let denied = request(app.clone(), Method::GET, "/api/resources", None).await;
    assert_eq!(denied.status(), StatusCode::UNAUTHORIZED);
    assert_eq!(source.calls.load(Ordering::SeqCst), 0);

    let denied_role = request(
        app.clone(),
        Method::GET,
        "/api/resources",
        Some("user-oidc"),
    )
    .await;
    assert_eq!(denied_role.status(), StatusCode::FORBIDDEN);
    assert_eq!(source.calls.load(Ordering::SeqCst), 0);

    let response = request(
        app.clone(),
        Method::GET,
        "/api/resources?token=fixture-token",
        None,
    )
    .await;
    assert_eq!(response.status(), StatusCode::OK);
    let payload: Value = serde_json::from_slice(&body(response).await).unwrap();
    assert_eq!(payload["host"]["memory_total_mb"], 8192);

    let expected_length = request(
        app.clone(),
        Method::GET,
        "/api/resources",
        Some("system-token"),
    )
    .await;
    let expected_length = body(expected_length).await.len().to_string();
    let head = request(
        app.clone(),
        Method::HEAD,
        "/api/resources",
        Some("system-token"),
    )
    .await;
    assert_eq!(head.status(), StatusCode::OK);
    assert_eq!(head.headers()[header::CONTENT_LENGTH], expected_length);
    assert!(body(head).await.is_empty());

    for method in [Method::POST, Method::OPTIONS] {
        let response = request(app.clone(), method, "/api/resources", Some("system-token")).await;
        assert_eq!(response.status(), StatusCode::METHOD_NOT_ALLOWED);
        assert_eq!(response.headers()[header::ALLOW], "GET, HEAD");
    }

    let response = request(
        app.clone(),
        Method::GET,
        "/api/resources?top=3",
        Some("system-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    assert_eq!(
        serde_json::from_slice::<Value>(&body(response).await).unwrap()["error"]["code"],
        "unsupported_parameter"
    );
    assert_eq!(source.calls.load(Ordering::SeqCst), 3);
}

#[tokio::test]
async fn resource_source_failure_is_unavailable_and_does_not_claim_a_snapshot() {
    let source = Arc::new(FakeResources::default());
    source.fail.store(true, Ordering::SeqCst);
    let response = request(
        app_with_resources(source.clone()),
        Method::GET,
        "/api/resources",
        Some("system-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(
        serde_json::from_slice::<Value>(&body(response).await).unwrap()["error"]["code"],
        "resources_unavailable"
    );
    assert_eq!(source.calls.load(Ordering::SeqCst), 1);
}

#[tokio::test]
async fn one_router_can_mount_both_additional_read_only_sources() {
    let apertures = Arc::new(FakeApertures::default());
    let resources = Arc::new(FakeResources::default());
    let app = router_with_read_sources(
        Arc::new(FakeAuth),
        Arc::new(FakeStatus::default()),
        OptionalReadSources {
            apertures: Some(apertures.clone()),
            resources: Some(resources.clone()),
            view: None,
            projects: None,
        },
    );

    let aperture_response = request(
        app.clone(),
        Method::GET,
        "/api/apertures",
        Some("system-token"),
    )
    .await;
    let resource_response = request(app, Method::GET, "/api/resources", Some("system-token")).await;
    assert_eq!(aperture_response.status(), StatusCode::OK);
    assert_eq!(resource_response.status(), StatusCode::OK);
    assert_eq!(apertures.calls.load(Ordering::SeqCst), 1);
    assert_eq!(resources.calls.load(Ordering::SeqCst), 1);
}

fn project_app(
    access: Option<ozagia_status_api::project_access::ProjectAccess>,
    source: Arc<FakeProjects>,
) -> axum::Router {
    router_with_projects(
        Arc::new(ProjectAuth { access }),
        Arc::new(FakeStatus::default()),
        source,
    )
}

#[tokio::test]
async fn project_route_passes_only_host_authorized_scope_to_source() {
    let source = Arc::new(FakeProjects::default());
    let access = ozagia_status_api::project_access::ProjectAccess::from_roles(
        std::collections::BTreeMap::from([
            ("project-a".to_owned(), ProjectRole::Viewer),
            ("project-b".to_owned(), ProjectRole::Owner),
        ]),
    );
    let app = project_app(Some(access), source.clone());

    let response = request(
        app,
        Method::GET,
        "/api/projects?project_id=project-a&limit=25",
        Some("user-oidc"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::OK);
    let payload: Value = serde_json::from_slice(&body(response).await).unwrap();
    assert_eq!(payload["local_writes"], false);
    let query = source.queries.lock().unwrap()[0].clone();
    assert_eq!(query.project_id.as_deref(), Some("project-a"));
    assert_eq!(
        query.visible_project_ids,
        Some(vec!["project-a".into(), "project-b".into()])
    );
    assert_eq!(query.limit, 25);
}

#[tokio::test]
async fn project_route_projects_local_writes_from_host_policy_and_sign_in() {
    let source = Arc::new(FakeProjects::default());
    source.writes_enabled.store(true, Ordering::SeqCst);
    let access = ozagia_status_api::project_access::ProjectAccess::from_roles(
        std::collections::BTreeMap::from([("project-a".to_owned(), ProjectRole::Viewer)]),
    );
    let app = project_app(Some(access), source);

    let signed_in = request(app.clone(), Method::GET, "/api/projects", Some("user-oidc")).await;
    let public = request(app, Method::GET, "/api/projects", Some("public-read-only")).await;
    assert_eq!(signed_in.status(), StatusCode::OK);
    assert_eq!(public.status(), StatusCode::OK);
    let signed_in: Value = serde_json::from_slice(&body(signed_in).await).unwrap();
    let public: Value = serde_json::from_slice(&body(public).await).unwrap();
    assert_eq!(signed_in["local_writes"], true);
    assert_eq!(public["local_writes"], false);
}

#[tokio::test]
async fn project_route_conceals_unknown_ids_and_denies_before_source_call() {
    let source = Arc::new(FakeProjects::default());
    let access = ozagia_status_api::project_access::ProjectAccess::from_roles(
        std::collections::BTreeMap::from([("allowed".to_owned(), ProjectRole::Viewer)]),
    );
    let app = project_app(Some(access), source.clone());

    let hidden = request(
        app.clone(),
        Method::GET,
        "/api/projects?project_id=registered-hidden",
        Some("user-oidc"),
    )
    .await;
    let unknown = request(
        app,
        Method::GET,
        "/api/projects?project_id=not-registered",
        Some("user-oidc"),
    )
    .await;
    assert_eq!(hidden.status(), StatusCode::FORBIDDEN);
    assert_eq!(unknown.status(), StatusCode::FORBIDDEN);
    assert_eq!(body(hidden).await, body(unknown).await);
    assert_eq!(source.calls.load(Ordering::SeqCst), 0);
}

#[tokio::test]
async fn legacy_authenticator_without_combined_project_grants_fails_closed() {
    let source = Arc::new(FakeProjects::default());
    let app = router_with_projects(
        Arc::new(FakeAuth),
        Arc::new(FakeStatus::default()),
        source.clone(),
    );
    let response = request(app, Method::GET, "/api/projects", Some("system-token")).await;
    assert_eq!(response.status(), StatusCode::FORBIDDEN);
    assert_eq!(source.calls.load(Ordering::SeqCst), 0);
}

#[tokio::test]
async fn system_outcome_without_project_grants_and_invalid_queries_fail_closed() {
    let source = Arc::new(FakeProjects::default());
    let app = project_app(Some(Default::default()), source.clone());
    let system = request(
        app.clone(),
        Method::GET,
        "/api/projects",
        Some("system-oidc"),
    )
    .await;
    let invalid = request(
        app,
        Method::GET,
        "/api/projects?limit=0",
        Some("system-oidc"),
    )
    .await;
    assert_eq!(system.status(), StatusCode::OK);
    assert_eq!(
        source.queries.lock().unwrap()[0].visible_project_ids,
        Some(vec![])
    );
    assert_eq!(invalid.status(), StatusCode::BAD_REQUEST);
    assert_eq!(source.calls.load(Ordering::SeqCst), 1);
}

#[tokio::test]
async fn view_route_preserves_query_contract_and_allows_signed_in_readers() {
    let source = Arc::new(FakeView::default());
    let app = app_with_view(source.clone());
    let response = request(
        app.clone(),
        Method::GET,
        "/api/view?aperture=system_map&depth=0&node=core%2Fmemory",
        Some("user-oidc"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::OK);
    let payload: Value = serde_json::from_slice(&body(response).await).unwrap();
    assert_eq!(payload["aperture"], "system_map");
    assert_eq!(payload["depth"], 0);
    assert_eq!(payload["node"], "core/memory");
    assert_eq!(
        source.requests.lock().unwrap()[0],
        ViewRequest {
            aperture: "system_map".into(),
            depth: Some(0),
            node: Some("core/memory".into()),
        }
    );

    let public = request(
        app.clone(),
        Method::GET,
        "/api/view?token=fixture-token",
        Some("public-read-only"),
    )
    .await;
    assert_eq!(public.status(), StatusCode::OK);
    assert_eq!(source.calls.load(Ordering::SeqCst), 2);

    let head = request(app, Method::HEAD, "/api/view", Some("system-token")).await;
    assert_eq!(head.status(), StatusCode::OK);
    assert_eq!(head.headers()[header::CONTENT_LENGTH], "63");
    assert!(body(head).await.is_empty());
    assert_eq!(source.calls.load(Ordering::SeqCst), 3);
}

#[tokio::test]
async fn view_route_refuses_bad_queries_and_denied_callers_before_source_access() {
    let source = Arc::new(FakeView::default());
    let app = app_with_view(source.clone());
    for query in [
        "?unknown=x",
        "?aperture=../private",
        "?depth=-1",
        "?depth=33",
        "?depth=999999999999999999999999999999999999",
    ] {
        let response = request(
            app.clone(),
            Method::GET,
            &format!("/api/view{query}"),
            Some("user-oidc"),
        )
        .await;
        assert_eq!(response.status(), StatusCode::BAD_REQUEST, "{query}");
    }
    for identity in [None, Some("signed-out-oidc")] {
        let response = request(app.clone(), Method::GET, "/api/view", identity).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
    }
    let denied_public_status =
        request(app, Method::GET, "/api/status", Some("public-read-only")).await;
    assert_eq!(denied_public_status.status(), StatusCode::FORBIDDEN);
    assert_eq!(source.calls.load(Ordering::SeqCst), 0);
}

#[tokio::test]
async fn view_source_errors_keep_missing_and_invalid_outcomes_distinct() {
    let source = Arc::new(FakeView::default());
    let app = app_with_view(source.clone());
    for (error, status, code) in [
        (
            ViewSourceError::MissingGraph,
            StatusCode::NOT_FOUND,
            "missing_graph",
        ),
        (
            ViewSourceError::InvalidGraph,
            StatusCode::BAD_REQUEST,
            "invalid_graph",
        ),
        (
            ViewSourceError::UnknownAperture,
            StatusCode::BAD_REQUEST,
            "unknown_aperture",
        ),
        (
            ViewSourceError::InvalidView,
            StatusCode::BAD_REQUEST,
            "invalid_view",
        ),
        (
            ViewSourceError::Unavailable,
            StatusCode::SERVICE_UNAVAILABLE,
            "view_unavailable",
        ),
    ] {
        *source.fail.lock().unwrap() = Some(error);
        let response = request(app.clone(), Method::GET, "/api/view", Some("user-oidc")).await;
        assert_eq!(response.status(), status);
        assert_eq!(
            serde_json::from_slice::<Value>(&body(response).await).unwrap()["error"]["code"],
            code
        );
    }
    assert_eq!(source.calls.load(Ordering::SeqCst), 5);
}

#[test]
fn report_view_source_composes_bounded_graph_read_and_pure_projection() {
    let fixture: Value =
        serde_json::from_str(include_str!("../fixtures/view-route-case.v1.json")).unwrap();
    let case = &fixture["cases"][0];
    let tree = PrivateTree::new();
    std::fs::write(tree.0.join("graph.json"), case["graph"].to_string()).unwrap();
    let catalog = json!({
        case["aperture"]["id"].as_str().unwrap(): case["aperture"].clone()
    });
    let source = ReportViewSource::new(
        "/repo".into(),
        tree.0.clone(),
        "graph.json".into(),
        1024 * 1024,
        Arc::new(Catalog(catalog)),
    );
    let actual = source
        .view(&ViewRequest {
            aperture: case["aperture"]["id"].as_str().unwrap().to_owned(),
            depth: None,
            node: None,
        })
        .unwrap();
    assert_eq!(actual["nodes"], case["expected"]["nodes"]);
    assert_eq!(actual["edges"], case["expected"]["edges"]);
    assert_eq!(actual["groups"], case["expected"]["groups"]);
    assert_eq!(actual["snapshot"]["root"], "/repo");
    assert!(actual["provenance"]["sources"]
        .as_array()
        .unwrap()
        .contains(&json!(tree.0.join("graph.json").to_string_lossy())));
}

#[test]
fn report_view_source_uses_shared_default_relative_and_absolute_state_roots() {
    let fixture: Value =
        serde_json::from_str(include_str!("../fixtures/view-route-case.v1.json")).unwrap();
    let case = &fixture["cases"][0];
    let tree = PrivateTree::new();
    let project = tree.0.join("project");
    let external_state = tree.0.join("external-state");
    std::fs::create_dir_all(&project).unwrap();
    std::fs::create_dir_all(&external_state).unwrap();
    let catalog = Arc::new(Catalog(json!({
        case["aperture"]["id"].as_str().unwrap(): case["aperture"].clone()
    })));

    let cases = [
        (None, project.join(".ozagia")),
        (Some("state".into()), project.join("state")),
        (Some(external_state.clone()), external_state),
    ];
    for (override_path, state_root) in cases {
        std::fs::create_dir_all(&state_root).unwrap();
        std::fs::write(state_root.join("graph.json"), case["graph"].to_string()).unwrap();
        let source = ReportViewSource::for_project_root(
            project.clone(),
            override_path,
            "graph.json".into(),
            1024 * 1024,
            catalog.clone(),
        );
        let view = source
            .view(&ViewRequest {
                aperture: case["aperture"]["id"].as_str().unwrap().into(),
                depth: None,
                node: None,
            })
            .unwrap();
        assert_eq!(view["nodes"], case["expected"]["nodes"]);
    }
}

#[test]
fn report_view_source_refuses_missing_and_over_limit_graphs() {
    let tree = PrivateTree::new();
    let catalog = Arc::new(Catalog(json!({})));
    let request = ViewRequest {
        aperture: "architecture".into(),
        depth: None,
        node: None,
    };
    let missing = ReportViewSource::new(
        "/repo".into(),
        tree.0.clone(),
        "missing.json".into(),
        1024,
        catalog.clone(),
    );
    assert_eq!(missing.view(&request), Err(ViewSourceError::MissingGraph));

    std::fs::write(tree.0.join("graph.json"), b"{}").unwrap();
    let oversized = ReportViewSource::new(
        "/repo".into(),
        tree.0.clone(),
        "graph.json".into(),
        1,
        catalog,
    );
    assert_eq!(oversized.view(&request), Err(ViewSourceError::InvalidGraph));
}

#[test]
fn report_view_source_classifies_malformed_and_non_object_json_as_invalid_graph() {
    let tree = PrivateTree::new();
    let request = ViewRequest {
        aperture: "architecture".into(),
        depth: None,
        node: None,
    };
    let source = ReportViewSource::new(
        "/repo".into(),
        tree.0.clone(),
        "graph.json".into(),
        1024,
        Arc::new(Catalog(json!({}))),
    );
    for contents in [b"{".as_slice(), b"[]".as_slice()] {
        std::fs::write(tree.0.join("graph.json"), contents).unwrap();
        assert_eq!(source.view(&request), Err(ViewSourceError::InvalidGraph));
    }
}

#[cfg(unix)]
#[test]
fn report_view_source_refuses_symlinked_graph_files() {
    use std::os::unix::fs::symlink;

    let tree = PrivateTree::new();
    std::fs::write(tree.0.join("real.json"), b"{}").unwrap();
    symlink(tree.0.join("real.json"), tree.0.join("graph.json")).unwrap();
    let source = ReportViewSource::new(
        "/repo".into(),
        tree.0.clone(),
        "graph.json".into(),
        1024,
        Arc::new(Catalog(json!({}))),
    );
    assert_eq!(
        source.view(&ViewRequest {
            aperture: "architecture".into(),
            depth: None,
            node: None,
        }),
        Err(ViewSourceError::Unavailable)
    );
}
