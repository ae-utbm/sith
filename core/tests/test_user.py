import itertools
from datetime import timedelta
from unittest import mock

import pytest
from django.conf import settings
from django.contrib import auth
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.utils.timezone import now
from django.views.generic import DetailView
from model_bakery import baker, seq
from model_bakery.recipe import Recipe, foreign_key
from pytest_django.asserts import assertRedirects

from com.models import News
from core.baker_recipes import (
    old_subscriber_user,
    subscriber_user,
    very_old_subscriber_user,
)
from core.models import AnonymousUser, Group, SithFile, User
from core.views import UserTabsMixin
from counter.baker_recipes import sale_recipe
from counter.models import Counter, Customer, Permanency, Refilling, Selling
from counter.utils import is_logged_in_counter
from eboutic.models import Invoice, InvoiceItem


class TestSearchUsers(TestCase):
    @classmethod
    def setUpTestData(cls):
        # News.author has on_delete=PROTECT, so news must be deleted beforehand
        News.objects.all().delete()
        SithFile.objects.all().delete()
        User.objects.all().delete()
        user_recipe = Recipe(
            User,
            first_name=seq("First", suffix="Name"),
            last_name=seq("Last", suffix="Name"),
            nick_name=seq("Nick", suffix="Name"),
        )
        cls.users = [
            user_recipe.make(last_login=None),
            *user_recipe.make(
                last_login=seq(now() - timedelta(days=30), timedelta(days=1)),
                _quantity=10,
                _bulk_create=True,
            ),
        ]
        call_command("update_index", "core", "--remove")

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        # restore the index
        call_command("update_index", "core", "--remove")


class TestSearchUsersAPI(TestSearchUsers):
    def test_order(self):
        """Test that users are ordered by last login date."""
        self.client.force_login(subscriber_user.make())

        response = self.client.get(
            reverse("api:search_users", query={"search": "First"})
        )
        assert response.status_code == 200
        assert response.json()["count"] == 11
        # The users are ordered by last login date, so we need to reverse the list
        assert [r["id"] for r in response.json()["results"]] == [
            u.id for u in self.users[::-1]
        ]

    def test_search_case_insensitive(self):
        """Test that the search is case-insensitive."""
        self.client.force_login(subscriber_user.make())

        expected = [u.id for u in self.users[::-1]]
        for term in ["first", "First", "FIRST"]:
            response = self.client.get(
                reverse("api:search_users", query={"search": term})
            )
            assert response.status_code == 200
            assert response.json()["count"] == 11
            assert [r["id"] for r in response.json()["results"]] == expected

    def test_search_nick_name(self):
        """Test that the search can be done on the nickname."""
        # hidden users should not be in the final result,
        # even when the nickname matches
        self.users[10].is_viewable = False
        self.users[10].save()
        self.client.force_login(subscriber_user.make())

        # this should return users with nicknames Nick11, Nick10 and Nick1
        response = self.client.get(
            reverse("api:search_users", query={"search": "Nick1"})
        )
        assert response.status_code == 200
        assert [r["id"] for r in response.json()["results"]] == [
            self.users[9].id,
            self.users[0].id,
        ]

    def test_search_special_characters(self):
        """Test that the search can be done on special characters."""
        belix = baker.make(User, nick_name="Bélix")
        call_command("update_index", "core")
        self.client.force_login(subscriber_user.make())

        # this should return users with first names First1 and First10
        response = self.client.get(reverse("api:search_users", query={"search": "bél"}))
        assert response.status_code == 200
        assert [r["id"] for r in response.json()["results"]] == [belix.id]

    @mock.create_autospec(is_logged_in_counter, return_value=True)
    def test_search_as_barman(self):
        # barmen should also see hidden users
        self.users[10].is_viewable = False
        self.users[10].save()
        response = self.client.get(
            reverse("api:search_users", query={"search": "Nick1"})
        )
        assert response.status_code == 200
        assert [r["id"] for r in response.json()["results"]] == [
            self.users[10].id,
            self.users[9].id,
            self.users[0].id,
        ]


class TestSearchUsersView(TestSearchUsers):
    """Test the search user view (`GET /search`)."""

    def test_page_ok(self):
        """Just test that the page loads."""
        self.client.force_login(subscriber_user.make())
        response = self.client.get(reverse("core:search"))
        assert response.status_code == 200

    def test_search_with_whitelist_unique(self):
        """Test that when a user has a whitelist and appears in the results,
        it appears only once.

        This is a regression test (cf #1463)
        """
        user = subscriber_user.make(is_viewable=False)
        user.whitelisted_users.add(
            *subscriber_user.make(_quantity=4, _bulk_create=True)
        )
        self.client.force_login(user)
        response = self.client.get(
            reverse("core:search", query={"query": user.last_name})
        )
        assert response.context_data["users"] == [user]


@pytest.mark.django_db
def test_user_account_not_found(client: Client):
    client.force_login(baker.make(User, is_superuser=True))
    user = baker.make(User)
    res = client.get(reverse("core:user_account", kwargs={"user_id": user.id}))
    assert res.status_code == 404
    res = client.get(
        reverse(
            "core:user_account_detail",
            kwargs={"user_id": user.id, "year": 2024, "month": 10},
        )
    )
    assert res.status_code == 404


@pytest.mark.django_db
def test_is_deleted_barman_shown_as_deleted(client: Client):
    customer = baker.make(Customer)
    date = now()
    sale_recipe.make(
        seller=iter([None, baker.make(User)]),
        customer=customer,
        date=date,
        _quantity=2,
        _bulk_create=True,
    )
    client.force_login(customer.user)
    res = client.get(
        reverse(
            "core:user_account_detail",
            kwargs={
                "user_id": customer.user.id,
                "year": date.year,
                "month": date.month,
            },
        )
    )
    assert res.status_code == 200


class TestFilterInactive(TestCase):
    @classmethod
    def setUpTestData(cls):
        time_active = now() - settings.SITH_ACCOUNT_INACTIVITY_DELTA + timedelta(days=1)
        time_inactive = time_active - timedelta(days=3)
        counter, seller = baker.make(Counter), baker.make(User)
        sale_recipe = Recipe(
            Selling, counter=counter, club=counter.club, seller=seller, unit_price=0
        )

        cls.users = [
            baker.make(User),
            subscriber_user.make(),
            old_subscriber_user.make(),
            *very_old_subscriber_user.make(_quantity=3),
        ]
        sale_recipe.make(customer=cls.users[3].customer, date=time_active)
        baker.make(
            Refilling,
            customer=cls.users[4].customer,
            date=time_active,
            counter=counter,
            amount=1,
        )
        sale_recipe.make(customer=cls.users[5].customer, date=time_inactive)

    def test_filter_inactive(self):
        res = User.objects.filter(id__in=[u.id for u in self.users]).filter_inactive()
        assert list(res) == [self.users[0], self.users[5]]


@pytest.mark.django_db
def test_user_invoice_with_multiple_items():
    """Test that annotate_total() works when invoices contain multiple items."""
    user: User = subscriber_user.make()
    item_recipe = Recipe(InvoiceItem, invoice=foreign_key(Recipe(Invoice, user=user)))
    item_recipe.make(_quantity=3, quantity=1, unit_price=5)
    item_recipe.make(_quantity=1, quantity=1, unit_price=5)
    item_recipe.make(_quantity=2, quantity=1, unit_price=iter([5, 8]))
    res = list(
        Invoice.objects.filter(user=user)
        .annotate_total()
        .order_by("-total")
        .values_list("total", flat=True)
    )
    assert res == [15, 13, 5]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("first_name", "last_name", "expected"),
    [
        ("Auguste", "Bartholdi", "abartholdi2"),  # ville du lion rpz
        ("Aristide", "Denfert-Rochereau", "adenfertrochereau"),
        ("John", "Dôe", "jdoe"),  # with an accent
    ],
)
def test_generate_username(first_name: str, last_name: str, expected: str):
    baker.make(
        User,
        username=iter(["abar", "abartholdi", "abartholdi1", "abar1"]),
        _quantity=4,
        _bulk_create=True,
    )
    new_user = User(first_name=first_name, last_name=last_name, email="a@example.com")
    new_user.generate_username()
    assert new_user.username == expected


@pytest.mark.django_db
def test_user_added_to_public_group():
    """Test that newly created users are added to the public group"""
    user = baker.make(User)
    assert user.groups.filter(pk=settings.SITH_GROUP_PUBLIC_ID).exists()
    assert user.is_in_group(pk=settings.SITH_GROUP_PUBLIC_ID)


@pytest.mark.django_db
def test_user_update_groups(client: Client):
    client.force_login(baker.make(User, is_superuser=True))
    manageable_groups = baker.make(Group, is_manually_manageable=True, _quantity=3)
    hidden_groups = baker.make(Group, is_manually_manageable=False, _quantity=4)
    user = baker.make(User, groups=[*manageable_groups[1:], *hidden_groups[:3]])
    response = client.post(
        reverse("core:user_groups", kwargs={"user_id": user.id}),
        data={"groups": [manageable_groups[0].id, manageable_groups[1].id]},
    )
    assertRedirects(response, user.get_absolute_url())
    # only the manually manageable groups should have changed
    assert set(user.groups.all()) == {
        Group.objects.get(pk=settings.SITH_GROUP_PUBLIC_ID),
        manageable_groups[0],
        manageable_groups[1],
        *hidden_groups[:3],
    }


@pytest.mark.django_db
def test_user_update_groups_non_admin(client: Client):
    """Test that a non-admin user can update the groups it is allowed to."""
    managed_group = baker.make(Group, is_manually_manageable=True)
    other_group = baker.make(Group, is_manually_manageable=True)
    operator = subscriber_user.make(
        groups=[baker.make(Group, managed_groups=[managed_group])]
    )
    user = baker.make(User, groups=[other_group])
    client.force_login(operator)
    response = client.post(
        reverse("core:user_groups", kwargs={"user_id": user.id}),
        data={"groups": [managed_group.id]},
    )
    assertRedirects(response, user.get_absolute_url())
    # the manageable group should have been attributed
    # and the non-manageable groups should be kept
    assert set(user.groups.all()) == {
        Group.objects.get(pk=settings.SITH_GROUP_PUBLIC_ID),
        managed_group,
        other_group,
    }


@pytest.mark.django_db
def test_user_update_groups_denied(client: Client):
    """Test that a user that can manage no group cannot access the page at all."""
    operator = subscriber_user.make(groups=[baker.make(Group)])
    user = baker.make(User)
    client.force_login(operator)
    response = client.get(reverse("core:user_groups", kwargs={"user_id": user.id}))
    assert response.status_code == 403
    response = client.post(
        reverse("core:user_groups", kwargs={"user_id": user.id}),
        data={"groups": [baker.make(Group).id]},
    )
    assert response.status_code == 403
    # no group should have been attributed at all
    assert set(user.groups.all()) == {
        Group.objects.get(pk=settings.SITH_GROUP_PUBLIC_ID)
    }


@pytest.mark.django_db
def test_logout(client: Client):
    user = baker.make(User)
    client.force_login(user)
    res = client.post(reverse("core:logout"))
    assertRedirects(res, reverse("core:login"))
    assert auth.get_user(client).is_anonymous


class UserTabTestView(UserTabsMixin, DetailView): ...


@pytest.mark.django_db
@pytest.mark.parametrize(
    ["user_factory", "expected_tabs"],
    [
        (
            subscriber_user.make,
            [
                "infos",
                "godfathers",
                "pictures",
                "tools",
                "edit",
                "prefs",
                "clubs",
                "timetable",
                "stats",
                "account",
            ],
        ),
        (
            # this user is superuser, but still won't see a few tabs,
            # because he is not subscribed
            lambda: baker.make(User, is_superuser=True),
            [
                "infos",
                "godfathers",
                "pictures",
                "tools",
                "edit",
                "prefs",
                "clubs",
                "timetable",
                "groups",
            ],
        ),
    ],
)
def test_displayed_user_self_tabs(user_factory, expected_tabs: list[str]):
    """Test that a user can view the appropriate tabs in its own profile"""
    user = user_factory()
    request = RequestFactory().get("")
    request.user = user
    view = UserTabTestView()
    view.setup(request)
    view.object = user
    tabs = [tab["slug"] for tab in view.get_list_of_tabs()]
    assert tabs == expected_tabs


@pytest.mark.django_db
@pytest.mark.parametrize(
    ["user_factory", "expected_tabs"],
    [
        (subscriber_user.make, ["infos", "godfathers", "pictures", "clubs"]),
        (
            # this user is superuser, but still won't see a few tabs,
            # because he is not subscribed
            lambda: baker.make(User, is_superuser=True),
            [
                "infos",
                "godfathers",
                "pictures",
                "edit",
                "prefs",
                "clubs",
                "timetable",
                "groups",
                "stats",
                "account",
            ],
        ),
        (
            # this user is in a group that is allowed to manage another group
            # so the groups tab should be displayed
            lambda: subscriber_user.make(
                groups=[
                    baker.make(
                        Group,
                        managed_groups=[baker.make(Group, is_manually_manageable=True)],
                    )
                ]
            ),
            ["infos", "godfathers", "pictures", "clubs", "groups"],
        ),
    ],
)
def test_displayed_other_user_tabs(user_factory, expected_tabs: list[str]):
    """Test that a user can view the appropriate tabs in another user's profile."""
    request_user = user_factory()
    request = RequestFactory().get("")
    request.user = request_user
    view = UserTabTestView()
    view.setup(request)
    view.object = subscriber_user.make()  # user whose page is being seen
    tabs = [tab["slug"] for tab in view.get_list_of_tabs()]
    assert tabs == expected_tabs


@pytest.mark.django_db
class TestRedirectMe:
    @pytest.mark.parametrize(
        "route", ["core:user_profile", "core:user_account", "core:user_edit"]
    )
    def test_redirect(self, client: Client, route: str):
        user = subscriber_user.make()
        client.force_login(user)
        target_url = reverse(route, kwargs={"user_id": user.id})
        src_url = target_url.replace(str(user.id), "me")
        assertRedirects(client.get(src_url), target_url)

    def test_anonymous_user(self, client: Client):
        url = reverse("core:user_me_redirect")
        assertRedirects(client.get(url), reverse("core:login", query={"next": url}))


@pytest.mark.parametrize("promo", [7, 22])
@pytest.mark.django_db
def test_promo_has_logo(promo):
    user = baker.make(User, promo=promo)
    assert user.promo_has_logo()


@pytest.mark.django_db
class TestUserQuerySetViewableBy:
    @pytest.fixture
    def users(self) -> list[User]:
        return [
            baker.make(User),
            subscriber_user.make(),
            *subscriber_user.make(is_viewable=False, _quantity=2),
        ]

    def test_admin_user(self, users: list[User]):
        user = baker.make(
            User, user_permissions=[Permission.objects.get(codename="view_hidden_user")]
        )
        viewable = User.objects.filter(id__in=[u.id for u in users]).viewable_by(user)
        assert set(viewable) == set(users)

    @pytest.mark.parametrize(
        "user_factory",
        [
            old_subscriber_user.make,
            lambda: old_subscriber_user.make(is_viewable=False),
            subscriber_user.make,
            lambda: subscriber_user.make(is_viewable=False),
        ],
    )
    def test_can_search(self, users: list[User], user_factory):
        user = user_factory()
        viewable = User.objects.filter(
            id__in=[u.id for u in [*users, user]]
        ).viewable_by(user)
        assert set(viewable) == {user, users[0], users[1]}

    def test_whitelist(self, users: list[User]):
        user = subscriber_user.make()
        users[3].whitelisted_users.add(user)
        viewable = User.objects.filter(id__in=[u.id for u in users]).viewable_by(user)
        assert set(viewable) == {users[0], users[1], users[3]}

    @pytest.mark.parametrize("user_factory", [lambda: baker.make(User), AnonymousUser])
    def test_not_subscriber(self, users: list[User], user_factory):
        user = user_factory()
        viewable = User.objects.filter(id__in=[u.id for u in users]).viewable_by(user)
        assert not viewable.exists()


@pytest.mark.django_db
def test_user_preferences(client: Client):
    user = subscriber_user.make()
    client.force_login(user)
    url = reverse("core:user_prefs", kwargs={"user_id": user.id})
    response = client.get(url)
    assert response.status_code == 200
    response = client.post(url, {"notify_on_click": "true"})
    assertRedirects(response, url)
    user.preferences.refresh_from_db()
    assert user.preferences.notify_on_click is True


@pytest.mark.django_db
@pytest.mark.parametrize("can_edit", [True, False])
def test_user_visibility(client: Client, monkeypatch, can_edit):
    # The view is a CanView, so just patch User.can_be_edited_by for the test
    monkeypatch.setattr("core.models.User.can_be_edited_by", lambda *args: can_edit)
    client.force_login(subscriber_user.make())

    user, other_user = subscriber_user.make(_quantity=2)
    url = reverse("core:user_visibility_fragment", kwargs={"user_id": user.id})
    response = client.get(url)
    assert response.status_code == 200 if can_edit else 403
    response = client.post(
        url,
        {
            "show_my_stats": False,
            "is_viewable": False,
            "whitelisted_users": [other_user.id],
        },
    )
    if not can_edit:
        assert response.status_code == 403
        return
    assertRedirects(response, url)
    user.refresh_from_db()
    user.preferences.refresh_from_db()
    assert user.is_viewable is False
    assert list(user.whitelisted_users.all()) == [other_user]
    assert user.preferences.show_my_stats is False


@pytest.mark.django_db
def test_user_stats(client: Client):
    user = subscriber_user.make()
    baker.make(
        Refilling, customer=user.customer, amount=settings.SITH_ACCOUNT_MAX_MONEY
    )
    bars = [b[0] for b in settings.SITH_COUNTER_BARS]
    baker.make(
        Permanency,
        end=now() - timedelta(days=5),
        start=now() - timedelta(days=5, hours=3),
        counter_id=itertools.cycle(bars),
        _quantity=5,
        _bulk_create=True,
    )
    sale_recipe.make(
        counter_id=itertools.cycle(bars),
        customer=user.customer,
        unit_price=1,
        quantity=1,
        _quantity=5,
    )
    client.force_login(user)
    response = client.get(reverse("core:user_stats", kwargs={"user_id": user.id}))
    assert response.status_code == 200


@pytest.mark.django_db
class TestChangeUserPassword:
    def test_as_root(self, client: Client, admin_user: User):
        client.force_login(admin_user)
        user = subscriber_user.make()
        url = reverse("core:password_root_change", kwargs={"user_id": user.id})
        response = client.get(url)
        assert response.status_code == 200
        response = client.post(
            url, {"new_password1": "poutou", "new_password2": "poutou"}
        )
        assertRedirects(response, reverse("core:password_change_done"))
        user.refresh_from_db()
        assert user.check_password("poutou") is True


@pytest.mark.django_db
class TestUserGodfather:
    @pytest.mark.parametrize("godfather", [True, False])
    def test_add_family(self, client: Client, godfather):
        user = subscriber_user.make()
        other_user = subscriber_user.make()
        client.force_login(user)
        url = reverse("core:user_godfathers", kwargs={"user_id": user.id})
        response = client.get(url)
        assert response.status_code == 200
        response = client.post(
            url,
            {"type": "godfather" if godfather else "godchild", "user": other_user.id},
        )
        assertRedirects(response, url)
        if godfather:
            assert user.godfathers.contains(other_user)
        else:
            assert user.godchildren.contains(other_user)

    def test_tree(self, client: Client):
        user = subscriber_user.make()
        client.force_login(user)
        response = client.get(
            reverse("core:user_godfathers_tree", kwargs={"user_id": user.id})
        )
        assert response.status_code == 200

    def test_remove_family(self, client: Client):
        user = subscriber_user.make()
        other_user = subscriber_user.make()
        user.godfathers.add(other_user)
        client.force_login(user)
        response = client.post(
            reverse(
                "core:user_godfathers_delete",
                kwargs={
                    "user_id": user.id,
                    "godfather_id": other_user.id,
                    "is_father": True,
                },
            )
        )
        assertRedirects(
            response, reverse("core:user_godfathers", kwargs={"user_id": user.id})
        )
        assert not user.godfathers.contains(other_user)
