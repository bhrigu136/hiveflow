"""Register feature modules on the existing tracker blueprint."""
from app.routes.growth import tracker_bp as tracker_bp
from app.routes.growth import plans  # noqa: F401
from app.routes.growth import planner  # noqa: F401
from app.routes.growth import daily  # noqa: F401
from app.routes.growth import career  # noqa: F401
from app.routes.growth import goals  # noqa: F401
