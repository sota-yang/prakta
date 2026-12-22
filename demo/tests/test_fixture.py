from prakta_demo.world import Seed


async def test_the_seed_fixture_starts_an_empty_instance(seed: Seed) -> None:
    agents = await seed.container.agents.list_agents()
    # What a fresh instance brings: the assistant and the reviewer.
    assert [a.id for a in agents] == ["main", "review"]


async def test_the_live_fixture_has_a_connected_main_machine(live_seed: Seed) -> None:
    machines = await live_seed.container.machines.list_machines()
    main = next(m for m in machines if m.get("is_main"))
    handle = await live_seed.container.machines.get(str(main["id"]))
    assert handle.id == str(main["id"])
