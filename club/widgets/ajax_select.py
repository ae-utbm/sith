from pydantic import TypeAdapter

from club.models import Club, ClubRole
from club.schemas import ClubRoleSchema, SimpleClubSchema
from core.views.widgets.ajax_select import (
    AutoCompleteSelect,
    AutoCompleteSelectMultiple,
)

_js = ["bundled/club/components/ajax-select-index.ts"]


class AutoCompleteSelectClub(AutoCompleteSelect):
    component_name = "club-ajax-select"
    model = Club
    adapter = TypeAdapter(list[SimpleClubSchema])

    js = _js


class AutoCompleteSelectMultipleClub(AutoCompleteSelectMultiple):
    component_name = "club-ajax-select"
    model = Club
    adapter = TypeAdapter(list[SimpleClubSchema])

    js = _js


class AutoCompleteSelectClubRole(AutoCompleteSelect):
    component_name = "club-role-ajax-select"
    model = ClubRole
    adapter = TypeAdapter(list[ClubRoleSchema])
    js = _js


class AutoCompleteSelectMultipleClubRole(AutoCompleteSelectMultiple):
    component_name = "club-role-ajax-select"
    model = ClubRole
    adapter = TypeAdapter(list[ClubRoleSchema])
    js = _js
