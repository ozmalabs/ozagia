use axum::{
    http::{header, HeaderValue, StatusCode},
    response::IntoResponse,
    routing::get,
    Router,
};
use leptos::prelude::*;
use leptos_axum::{generate_route_list, LeptosRoutes};

#[component]
fn App() -> impl IntoView {
    view! {
        <main>
            <h1>"Ozagia Rust UI pilot"</h1>
            <p>"A bounded Leptos server-rendered shell. This is not production wiring."</p>
            <form method="get" action="/">
                <label for="mode">"Mode"</label>
                <select id="mode" name="mode">
                    <option value="map">"Map"</option>
                    <option value="search">"Search"</option>
                    <option value="sessions">"Sessions"</option>
                </select>
                <button type="submit">"Open mode"</button>
            </form>
        </main>
    }
}

async fn health() -> impl IntoResponse {
    (StatusCode::OK, [(header::CONTENT_TYPE, "text/plain; charset=utf-8")], "ok")
}

#[tokio::main]
async fn main() {
    let conf = get_configuration(None).expect("load Leptos configuration");
    let options = conf.leptos_options;
    let routes = generate_route_list(App);
    let app = Router::new()
        .route("/healthz", get(health))
        .leptos_routes(&options, routes, App)
        .fallback(leptos_axum::file_and_error_handler(App))
        .layer(axum::middleware::map_response(|mut response: axum::response::Response| async move {
            response.headers_mut().insert(
                header::CONTENT_SECURITY_POLICY,
                HeaderValue::from_static("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"),
            );
            response
        }));

    let listener = tokio::net::TcpListener::bind("127.0.0.1:3000")
        .await
        .expect("bind 127.0.0.1:3000");
    axum::serve(listener, app).await.expect("serve pilot");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shell_renders_mode_selector() {
        let html = view! { <App/> }.to_html();
        assert!(html.contains("Ozagia Rust UI pilot"));
        assert!(html.contains("name=\"mode\""));
        assert!(html.contains("value=\"sessions\""));
    }
}
