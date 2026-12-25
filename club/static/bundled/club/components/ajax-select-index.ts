import type { escape_html } from "tom-select/src/utils";
import { AjaxSelect } from "#core:core/components/ajax-select-base";
import { registerComponent } from "#core:utils/web-components";
import {
  type ClubRoleSchema,
  type ClubSchema,
  clubroleFetchClubRoles,
  clubSearchClub,
} from "#openapi";

@registerComponent("club-ajax-select")
export class ClubAjaxSelect extends AjaxSelect {
  protected valueField = "id";
  protected labelField = "name";
  protected searchField = ["name"];

  protected async search(query: string) {
    const resp = await clubSearchClub({ query: { search: query } });
    if (resp.data) {
      return resp.data.results;
    }
    return [];
  }

  protected renderOption(item: ClubSchema, sanitize: typeof escape_html) {
    return `<div class="select-item">
            <span class="select-item-text">${sanitize(item.name)}</span>
          </div>`;
  }

  protected renderItem(item: ClubSchema, sanitize: typeof escape_html) {
    return `<span>${sanitize(item.name)}</span>`;
  }
}
@registerComponent("club-role-ajax-select")
export class ClubRoleAjaxSelect extends AjaxSelect {
  protected valueField = "id";
  protected labelField = "name";
  protected searchField = [];

  protected async search(query: string) {
    const resp = await clubroleFetchClubRoles({ query: { search: query } });
    if (resp.data) {
      return resp.data.results;
    }
    return [];
  }

  protected renderOption(item: ClubRoleSchema, sanitize: typeof escape_html) {
    return `<div class="select-item">
            <span class="select-item-text">${sanitize(`${item.club.name} - ${item.name}`)}</span>
          </div>`;
  }

  protected renderItem(item: ClubRoleSchema, sanitize: typeof escape_html) {
    return `<span>${sanitize(`${item.club.name} - ${item.name}`)}</span>`;
  }
}
