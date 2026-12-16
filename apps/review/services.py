def get_visitor_id(request):
    """Return the anonymous-browser identifier used for like deduplication."""
    if not request.session.session_key:
        request.session.create()
    return request.session.session_key