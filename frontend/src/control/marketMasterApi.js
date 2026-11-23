import { apiRequest } from "../api";

// The building and micro market master (SOS-P3-04). The Platform Admin only; the server checks the role.
const call = (method, params = {}) =>
	apiRequest({ url: `/api/method/sellos.intel.master_api.${method}`, method: "POST", params });

export const marketMasterApi = {
	markets: () => call("list_micro_markets"),
	buildings: (params = {}) => call("list_buildings", params),
	saveMarket: (values, name) => call("save_micro_market", name ? { values, name } : { values }),
	saveBuilding: (values, name) => call("save_building", name ? { values, name } : { values }),
	loadFile: (file_name) => call("load_master_file", { file_name }),
};
