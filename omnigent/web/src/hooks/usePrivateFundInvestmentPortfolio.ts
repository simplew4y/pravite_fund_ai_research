import { useQuery } from "@tanstack/react-query";

import {
  getPrivateFundInvestmentPortfolioOverview,
  getPrivateFundInvestmentPortfolioSeries,
} from "@/lib/privateFundInvestmentApi";

export const privateFundInvestmentPortfolioKeys = {
  overview: ["private-fund-investment-portfolio", "overview"] as const,
  series: (datasetIds: string[], window: number) =>
    ["private-fund-investment-portfolio", "series", datasetIds, window] as const,
};

const PORTFOLIO_REFRESH_OPTIONS = {
  refetchInterval: 60_000,
  refetchIntervalInBackground: false,
  refetchOnWindowFocus: true,
} as const;

export function usePrivateFundInvestmentPortfolioOverview() {
  return useQuery({
    queryKey: privateFundInvestmentPortfolioKeys.overview,
    queryFn: getPrivateFundInvestmentPortfolioOverview,
    ...PORTFOLIO_REFRESH_OPTIONS,
  });
}

export function usePrivateFundInvestmentPortfolioSeries(datasetIds: string[], window = 30) {
  return useQuery({
    queryKey: privateFundInvestmentPortfolioKeys.series(datasetIds, window),
    queryFn: () => getPrivateFundInvestmentPortfolioSeries(datasetIds, window),
    enabled: datasetIds.length > 0,
    ...PORTFOLIO_REFRESH_OPTIONS,
  });
}
