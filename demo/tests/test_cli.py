from prakta_demo import cli


def test_every_step_is_wired_in_order() -> None:
    names = [step.__name__.rsplit(".", 1)[-1] for step in cli.STEPS]
    assert names == ["setup", "agents", "projects", "extras", "chats", "work", "tasks", "clock"]
