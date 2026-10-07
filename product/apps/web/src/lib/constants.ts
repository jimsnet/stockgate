/** Dependency-free constants shared by the Node code and the (edge) middleware. */
export const LOGIN_PATH = "/login";
export const SESSION_COOKIE = "wms_session";
export const PATH_HEADER = "x-wms-path";
export const NONCE_HEADER = "x-nonce";
export const NAV_COOKIE = "wms_nav";
/** sidebar sections the user folded, comma-separated group keys */
export const NAV_GROUPS_COOKIE = "wms_nav_groups";
export const NAV_GROUPS = /^[a-z]{1,20}(,[a-z]{1,20}){0,19}$/;
export const FACILITY_COOKIE = "wms_facilities";
export const MAX_FACILITY_SELECTION = 50;
export const THEME_COOKIE = "wms_theme";
/** a preset key or a saved theme's UUID */
export const THEME_ID = /^([a-z]{1,20}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/;
