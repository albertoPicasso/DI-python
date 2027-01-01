import unittest

from di import Container, For


class OnlyAclose:
    async def aclose(self) -> None:
        pass


class Both:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True

    async def aclose(self) -> None:
        pass


class AsyncCloseTest(unittest.TestCase):
    def test_an_object_with_only_aclose_is_reported(self) -> None:
        for lifestyle in ("singleton", "scoped"):
            with self.subTest(lifestyle):
                container = Container()
                container.register(getattr(For(OnlyAclose), lifestyle)())
                owner = container.scope() if lifestyle == "scoped" else container
                owner.resolve(OnlyAclose)

                with self.assertRaises(ExceptionGroup) as context:
                    owner.close()

                self.assertRegex(str(context.exception.exceptions[0]), "not supported: OnlyAclose")

    def test_close_is_still_used_when_there_is_also_aclose(self) -> None:
        container = Container()
        container.register(For(Both))
        instance = container.resolve(Both)

        container.close()

        self.assertTrue(instance.closed)

    def test_externally_owned_is_not_reported(self) -> None:
        container = Container()
        container.register(For(OnlyAclose).externally_owned())
        container.resolve(OnlyAclose)

        container.close()

    def test_built_while_its_scope_closes(self) -> None:
        container = Container()

        class Late(OnlyAclose):
            def __init__(self) -> None:
                scope.close()

        container.register(For(Late).transient())
        scope = container.scope()

        with self.assertRaisesRegex(TypeError, "not supported: Late"):
            scope.resolve(Late)


if __name__ == "__main__":
    unittest.main()
