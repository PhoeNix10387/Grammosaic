from types import SimpleNamespace


def stub_responses_client(create):
    async def raw_response(**request):
        parsed = await create(**request)
        return SimpleNamespace(
            parse=lambda: parsed,
            http_response=SimpleNamespace(content=parsed.model_dump_json(warnings=False).encode()),
        )

    return SimpleNamespace(responses=SimpleNamespace(with_raw_response=SimpleNamespace(create=raw_response)))
