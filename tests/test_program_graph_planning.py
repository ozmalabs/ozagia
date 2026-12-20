from ozagia.program_graph.planning import conflicts, context, plan


def test_plan_cycles_and_supplier_first_waves():
    graph = {"app": ["lib"], "lib": ["cycle-a"], "cycle-a": ["cycle-b"], "cycle-b": ["cycle-a"]}
    assert plan(graph, ["cycle-a"]) == {
        "affected": ["app", "cycle-a", "cycle-b", "lib"],
        "waves": [[["cycle-a", "cycle-b"]], [["lib"]], [["app"]]],
    }


def test_plan_unknown_changed_node_and_independent_writers():
    result = plan({"one": [], "two": []}, ["one", "missing"])
    assert result == {"affected": ["missing", "one"], "waves": [[["missing"], ["one"]]]}
    assert conflicts({"reads": ["x"], "writes": ["y"]}, {"reads": ["y"], "writes": ["z"]}) == ["y"]
    assert conflicts({"writes": ["x"]}, {"writes": ["z"]}) == []


def test_context_is_bounded_deterministic_neighborhood():
    graph = {"app": ["lib", "other"], "lib": ["base"], "other": [], "base": []}
    assert context(graph, ["app"], 3) == ["app", "lib", "other"]
    assert context(graph, ["app"], 0) == []
