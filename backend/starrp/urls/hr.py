from starrp.views import hr


def register(router):
    router.register("hr/departments", hr.DepartmentViewSet, basename="hr-departments")
    router.register("hr/positions", hr.JobPositionViewSet, basename="hr-positions")
    router.register("hr/employees", hr.EmployeeViewSet, basename="hr-employees")
    router.register("hr/charges", hr.PayrollChargeViewSet, basename="hr-charges")
    router.register("hr/recruitment-forms", hr.RecruitmentFormViewSet, basename="hr-recruitment-forms")
    router.register("hr/applications", hr.JobApplicationViewSet, basename="hr-applications")
    router.register("hr/vacations", hr.VacationViewSet, basename="hr-vacations")
    router.register("hr/absences", hr.AbsenceViewSet, basename="hr-absences")
