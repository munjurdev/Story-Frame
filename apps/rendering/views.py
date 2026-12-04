from workspace.views import workspace


def renderer(request):
    return workspace(request, "renderer")


def subtitles(request):
    return workspace(request, "subtitles")
