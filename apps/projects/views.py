from workspace.views import workspace


def index(request):
    return workspace(request, "projects")
