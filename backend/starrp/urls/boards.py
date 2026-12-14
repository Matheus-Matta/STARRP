from starrp.views import agenda, boards


def register(router):
    router.register("people", boards.PeopleViewSet, basename="people")
    router.register("boards/columns", boards.BoardColumnViewSet, basename="board-columns")
    router.register("boards/tasks", boards.TaskViewSet, basename="board-tasks")
    router.register("boards", boards.BoardViewSet, basename="boards")
    router.register("agenda/events", agenda.CalendarEventViewSet, basename="agenda-events")
