"""An async resource: created by an async factory and closed with await."""

import asyncio

from di import Container, For

from .infrastructure.settings import Settings


class MailServer:
    def __init__(self, url: str) -> None:
        self.url = url

    async def send(self, message: str) -> None:
        await asyncio.sleep(0.01)
        print(f"  sent through {self.url}: {message}")

    async def aclose(self) -> None:
        print("  mail server disconnected")


async def connect_mail_server(settings: Settings) -> MailServer:
    await asyncio.sleep(0.01)
    print("  mail server connected")
    return MailServer(settings.mail_url)


class SendWelcome:
    def __init__(self, server: MailServer) -> None:
        self._server = server

    async def execute(self, name: str) -> None:
        await self._server.send(f"Welcome, {name}")


async def show_async() -> None:
    container = Container()
    container.register(
        For(Settings).instance(Settings("memory://demo", "shop@example.com", "smtp://local")),
        For(MailServer).using_factory(connect_mail_server),
        For(SendWelcome).transient(),
    )

    async def welcome(name: str) -> None:
        async with container.scope() as request:
            use_case = await request.resolve_async(SendWelcome)
            await use_case.execute(name)

    # Both tasks ask at once, and the server connects only once.
    async with container:
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(welcome("Ana"))
            tasks.create_task(welcome("Bob"))
