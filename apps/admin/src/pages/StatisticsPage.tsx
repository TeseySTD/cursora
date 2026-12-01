import type { SummaryResponse } from "@cursora/api-client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts";

import { PageBody, PageHeader } from "@/components/PageHeader";
import { ErrorAlert, LoadingRows } from "@/components/QueryState";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  type ChartConfig,
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
} from "@/components/ui/chart";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { sitesQuery, summaryQuery } from "@/lib/queries";
import { formatPercent } from "@/lib/sensitivity";

const RANGES = [7, 30] as const;

const chartConfig = {
  allow: { label: "Allow", color: "oklch(0.62 0.15 150)" },
  challenge: { label: "Challenge", color: "oklch(0.75 0.15 80)" },
  block: { label: "Block", color: "oklch(0.58 0.2 25)" },
} satisfies ChartConfig;

const TILES = [
  { key: "total", label: "Assessments" },
  { key: "allow", label: "Allowed" },
  { key: "challenge", label: "Challenged" },
  { key: "block", label: "Blocked" },
] as const;

function Tiles({ summary, days }: { summary: SummaryResponse; days: number }) {
  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
      {TILES.map(({ key, label }) => {
        const count = summary[key];
        const share = summary.total > 0 ? (count / summary.total) * 100 : 0;
        return (
          <Card key={key} data-testid={`tile-${key}`}>
            <CardHeader className="gap-2">
              <CardDescription className="text-xs font-medium">{label}</CardDescription>
              <CardTitle className="text-3xl font-bold tabular-nums">{count}</CardTitle>
              <p className="text-muted-foreground text-xs tabular-nums">
                {key === "total" ? `last ${days} days` : `${formatPercent(share)} of total`}
              </p>
            </CardHeader>
          </Card>
        );
      })}
    </div>
  );
}

function Summary({ siteId, days }: { siteId: number; days: number }) {
  const { data, isPending, isError } = useQuery(summaryQuery(siteId, days));

  if (isPending) return <LoadingRows />;
  if (isError) return <ErrorAlert what="statistics" />;
  return (
    <div className="flex flex-col gap-6">
      <Tiles summary={data} days={days} />
      <Card>
        <CardHeader>
          <CardTitle className="font-semibold">Decisions per day</CardTitle>
          <CardDescription>Allow / challenge / block counts of every assessment.</CardDescription>
        </CardHeader>
        <CardContent>
          {data.total === 0 ? (
            <p className="text-muted-foreground text-sm">No assessments in this period.</p>
          ) : (
            <ChartContainer config={chartConfig} className="h-72 w-full">
              <BarChart data={data.daily} accessibilityLayer>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={8} />
                <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={32} />
                <ChartTooltip content={<ChartTooltipContent />} />
                <ChartLegend content={<ChartLegendContent />} />
                <Bar dataKey="allow" stackId="decisions" fill="var(--color-allow)" />
                <Bar dataKey="challenge" stackId="decisions" fill="var(--color-challenge)" />
                <Bar dataKey="block" stackId="decisions" fill="var(--color-block)" />
              </BarChart>
            </ChartContainer>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export function StatisticsPage() {
  const { data: sites, isPending, isError } = useQuery(sitesQuery());
  const [pickedSite, setPickedSite] = useState<number | null>(null);
  const [days, setDays] = useState<number>(RANGES[0]);

  const siteId = pickedSite ?? sites?.[0]?.id;

  return (
    <>
      <PageHeader title="Statistics" description="How the Risk Engine decided for each site.">
        {sites && siteId !== undefined && (
          <>
            {sites.length > 1 && (
              <div className="flex flex-col gap-2">
                <Label id="site-picker-label">Site</Label>
                <Select value={String(siteId)} onValueChange={(v) => setPickedSite(Number(v))}>
                  <SelectTrigger className="w-56" aria-labelledby="site-picker-label">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {sites.map((site) => (
                      <SelectItem key={site.id} value={String(site.id)}>
                        {site.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            <ToggleGroup
              type="single"
              variant="outline"
              value={String(days)}
              // Radix reports "" when the active item is clicked again; keep the range.
              onValueChange={(v) => v && setDays(Number(v))}
              aria-label="Period"
            >
              {RANGES.map((range) => (
                <ToggleGroupItem key={range} value={String(range)}>
                  {range} days
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
          </>
        )}
      </PageHeader>
      <PageBody>
        {isPending ? (
          <LoadingRows />
        ) : isError ? (
          <ErrorAlert what="sites" />
        ) : siteId === undefined ? (
          <p className="text-muted-foreground text-sm">No sites yet.</p>
        ) : (
          <Summary siteId={siteId} days={days} />
        )}
      </PageBody>
    </>
  );
}
