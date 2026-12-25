import typing

from django import forms
from django.conf import settings
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.db.models.query import Prefetch
from django.utils.translation import gettext_lazy as _

from club.models import ClubRole
from club.widgets.ajax_select import (
    AutoCompleteSelectMultipleClubRole,
)
from core.models import Group, User, UserBan
from core.views.forms import FutureDateTimeField, SelectDateTime
from core.views.widgets.ajax_select import (
    AutoCompleteSelectMultiple,
    AutoCompleteSelectMultipleGroup,
    AutoCompleteSelectUser,
)


class MergeForm(forms.Form):
    user1 = forms.ModelChoiceField(
        label=_("User that will be kept"),
        required=True,
        widget=AutoCompleteSelectUser,
        queryset=User.objects.all(),
    )
    user2 = forms.ModelChoiceField(
        label=_("User that will be deleted"),
        required=True,
        widget=AutoCompleteSelectUser,
        queryset=User.objects.all(),
    )

    def clean(self):
        cleaned_data = super().clean()
        user1 = cleaned_data.get("user1")
        user2 = cleaned_data.get("user2")

        if user1.id == user2.id:
            raise ValidationError(_("You cannot merge two identical users."))

        return cleaned_data


class SelectUserForm(forms.Form):
    user = forms.ModelChoiceField(
        label=_("User to be selected"),
        required=True,
        widget=AutoCompleteSelectUser,
        queryset=User.objects.all(),
    )


class BanForm(forms.ModelForm):
    """Form to ban a user."""

    required_css_class = "required"

    class Meta:
        model = UserBan
        fields = ["user", "ban_group", "reason", "expires_at"]
        field_classes = {"expires_at": FutureDateTimeField}
        widgets = {
            "user": AutoCompleteSelectUser,
            "ban_group": forms.RadioSelect,
            "expires_at": SelectDateTime,
        }


class GroupPermissionsForm(forms.ModelForm):
    """A form to ease management by superusers.

    Manage permissions and club roles associated with the given group.
    This can also be achieved through the django admin interface,
    but with less clearness and ergonomic,
    as the django admin is scattered across many pages,
    whereas this form can be integrated in a single formset.
    """

    # the ClubRole <-> Group m2m relation is declared in ClubRole,
    # not in Group, so we must manage this manually.
    linked_roles = forms.ModelMultipleChoiceField(
        ClubRole.objects.all(),
        label=_("Linked club roles"),
        help_text=_(
            "When a user get one of those roles in a club, "
            "this group will be given to him"
        ),
        widget=AutoCompleteSelectMultipleClubRole,
        required=False,
    )

    class Meta:
        model = Group
        fields = ["permissions", "manageable_by"]
        widgets = {
            "permissions": AutoCompleteSelectMultiple,
            "manageable_by": AutoCompleteSelectMultipleGroup,
        }

    def __init__(self, *args, instance: Group | None = None, **kwargs):
        super().__init__(*args, instance=instance, **kwargs)
        if hasattr(instance, "club") or hasattr(instance, "club_board"):
            self.fields.pop("manageable_by")
        if not instance:
            return
        self.fields["permissions"].choices = [
            (p.id, f"{p.content_type.app_label}.{p.codename}")
            for p in instance.permissions.all()
        ]
        self.fields["linked_roles"].initial = instance.linked_roles.all()

    @typing.override
    def save(self, commit: bool = True):
        instance = super().save(commit=commit)
        if commit:
            instance.linked_roles.set(self.cleaned_data["linked_roles"])
        return instance


class GroupPermissionsBaseFormSet(forms.BaseModelFormSet):
    def __init__(self, *args, **kwargs):
        prefetch = Prefetch(
            "permissions", queryset=Permission.objects.select_related("content_type")
        )
        queryset = Group.objects.filter(
            ~Q(pk=settings.SITH_GROUP_ROOT_ID) & ~Q(permissions=None)
        ).prefetch_related(prefetch)
        super().__init__(*args, queryset=queryset, **kwargs)


GroupPermissionsFormSet = forms.modelformset_factory(
    Group,
    form=GroupPermissionsForm,
    formset=GroupPermissionsBaseFormSet,
    extra=0,
    edit_only=True,
)
