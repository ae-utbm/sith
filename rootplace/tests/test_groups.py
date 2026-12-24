from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from model_bakery import baker

from club.models import ClubRole
from core.models import Group, User


class TestGroups(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.permissions = baker.make(Permission, _quantity=3)
        cls.group = baker.make(Group, permissions=cls.permissions[:2])
        cls.url = reverse("rootplace:groups")

    def test_edit_groups(self):
        self.client.force_login(baker.make(User, is_superuser=True))
        club_role = baker.make(ClubRole)

        res = self.client.get(self.url)
        assert res.status_code == 200

        res = self.client.post(
            self.url,
            data={
                "form-INITIAL_FORMS": "1",
                "form-MAX_NUM_FORMS": "1000",
                "form-MIN_NUM_FORMS": "0",
                "form-TOTAL_FORMS": "1",
                "form-0-group_ptr": self.group.id,
                "form-0-linked_roles": [club_role.id],
                "form-0-permissions": [self.permissions[1].id, self.permissions[2].id],
            },
        )
        self.assertRedirects(res, self.url)
        self.group.refresh_from_db()
        assert set(self.group.linked_roles.all()) == {club_role}
        assert set(self.group.permissions.all()) == set(self.permissions[1:])
