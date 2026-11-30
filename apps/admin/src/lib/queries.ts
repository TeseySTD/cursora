import {
  insightsSummary,
  tenantGetSite,
  tenantListSites,
  tenantUpdateSite,
} from "@cursora/api-client";
import { queryOptions } from "@tanstack/react-query";

export const sitesQuery = () =>
  queryOptions({
    queryKey: ["sites"],
    queryFn: async () => (await tenantListSites({ throwOnError: true })).data,
  });

export const siteQuery = (siteId: number) =>
  queryOptions({
    queryKey: ["sites", siteId],
    queryFn: async () =>
      (await tenantGetSite({ path: { site_id: siteId }, throwOnError: true })).data,
  });

export const summaryQuery = (siteId: number, days: number) =>
  queryOptions({
    queryKey: ["insights", "summary", siteId, days],
    queryFn: async () =>
      (await insightsSummary({ query: { site_id: siteId, days }, throwOnError: true })).data,
  });

export async function updateSensitivity(siteId: number, sensitivity: number) {
  return (
    await tenantUpdateSite({
      path: { site_id: siteId },
      body: { sensitivity },
      throwOnError: true,
    })
  ).data;
}
