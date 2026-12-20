use ozagia_graph_pilot::admitted;

#[test]
fn admission_boundary() {
    assert!(admitted(8));
    assert!(!admitted(9));
}
