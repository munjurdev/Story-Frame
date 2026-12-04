from workspace.views import workspace


def thumbnails(request):
    return workspace(request, "thumbnails")


def metadata(request):
    return workspace(request, "metadata")


def youtube(request):
    return workspace(request, "youtube")
