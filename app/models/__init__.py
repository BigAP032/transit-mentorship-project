"""The tables, one file per table (the ORM part). Fields match docs/API.md.

Importing a model file is what tells Base about its table. This file imports every
table, so "from app.models import ..." makes sure create_all() sees all of them.
A new table file must be added here too, or its table won't be created.
"""

from app.models.message import Message
from app.models.route import Route
from app.models.route_stop import RouteStop
from app.models.segment import Segment
from app.models.stop import Stop
from app.models.user import User
