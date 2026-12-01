import type { SiteResponse } from "@cursora/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { toast } from "sonner";

import { PageBody, PageHeader } from "@/components/PageHeader";
import { ErrorAlert, LoadingRows } from "@/components/QueryState";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Slider } from "@/components/ui/slider";
import { siteQuery, updateSensitivity } from "@/lib/queries";
import { formatPercent, SENSITIVITY_MAX, SENSITIVITY_MIN, thresholds } from "@/lib/sensitivity";

/** Waits after the last release, so keyboard stepping does not send one PATCH per key press. */
const SAVE_DEBOUNCE_MS = 400;

function SensitivityCard({ site }: { site: SiteResponse }) {
  const queryClient = useQueryClient();
  // The value shown while it differs from the saved one; null means "show the saved value".
  const [draft, setDraft] = useState<number | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const sensitivity = draft ?? site.sensitivity;

  const save = useMutation({
    mutationFn: (value: number) => updateSensitivity(site.id, value),
    onSuccess: (updated, value) => {
      queryClient.setQueryData(siteQuery(site.id).queryKey, updated);
      void queryClient.invalidateQueries({ queryKey: ["sites"], exact: true });
      setDraft((current) => (current === value ? null : current));
      toast.success("Saved");
    },
    onError: () => {
      // Roll back to the last value the server confirmed.
      setDraft(null);
      toast.error("Could not save the sensitivity. The previous value was restored.");
    },
  });

  useEffect(() => () => clearTimeout(timer.current), []);

  const scheduleSave = (value: number) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      if (value !== site.sensitivity) save.mutate(value);
      else setDraft(null);
    }, SAVE_DEBOUNCE_MS);
  };

  const { challengeAt, blockAt } = thresholds(sensitivity);
  const bands = [
    { decision: "Allow", range: `0%–${formatPercent(challengeAt)}`, effect: "Passes invisibly" },
    {
      decision: "Challenge",
      range: `${formatPercent(challengeAt)}–${formatPercent(blockAt)}`,
      effect: "Checkbox, then the route CAPTCHA",
    },
    { decision: "Block", range: `${formatPercent(blockAt)}–100%`, effect: "Temporarily blocked" },
  ];

  return (
    <Card className="max-w-3xl">
      <CardHeader>
        <CardTitle className="font-semibold">Sensitivity and thresholds</CardTitle>
        <CardDescription>
          A higher sensitivity challenges and blocks at a lower risk score. At 100 every visitor is
          challenged.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <div className="flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <Label id="sensitivity-label">Risk sensitivity (0–100)</Label>
            <span
              className="bg-primary text-primary-foreground rounded-md px-2 py-0.5 text-sm font-semibold tabular-nums"
              data-testid="sensitivity-value"
            >
              {sensitivity}
            </span>
          </div>
          <Slider
            aria-labelledby="sensitivity-label"
            min={SENSITIVITY_MIN}
            max={SENSITIVITY_MAX}
            step={1}
            value={[sensitivity]}
            onValueChange={([value]) => setDraft(value ?? SENSITIVITY_MIN)}
            onValueCommit={([value]) => scheduleSave(value ?? SENSITIVITY_MIN)}
          />
          <div aria-hidden className="text-muted-foreground flex justify-between text-xs">
            <span>{SENSITIVITY_MIN} · permissive</span>
            <span>{SENSITIVITY_MAX} · strict</span>
          </div>
        </div>
        <ul className="grid gap-3 sm:grid-cols-3" aria-label="Decision by risk score">
          {bands.map((band) => (
            <li
              key={band.decision}
              className="bg-muted/50 flex flex-col gap-1 rounded-lg border p-3"
            >
              <span className="text-xs font-semibold tracking-wide uppercase">{band.decision}</span>
              <span className="text-lg font-bold tabular-nums">{band.range}</span>
              <span className="text-muted-foreground text-xs">{band.effect}</span>
            </li>
          ))}
        </ul>
        <p className="text-muted-foreground text-sm" data-testid="sensitivity-hint">
          Challenge from a risk score of {formatPercent(challengeAt)}, block from{" "}
          {formatPercent(blockAt)}. Changes are saved automatically.
        </p>
      </CardContent>
    </Card>
  );
}

export function SiteSettingsPage() {
  const { siteId } = useParams();
  const id = Number(siteId);
  const valid = Number.isInteger(id) && id > 0;
  const { data: site, isPending, isError } = useQuery({ ...siteQuery(id), enabled: valid });

  return (
    <>
      <PageHeader
        title={site?.name ?? "Site settings"}
        description={
          site && (
            <>
              Site key: <code className="bg-muted rounded px-1.5 py-0.5">{site.site_key}</code>
            </>
          )
        }
      >
        <Link to="/" className="text-sm underline-offset-4 hover:underline">
          ← All sites
        </Link>
      </PageHeader>
      <PageBody>
        {!valid || isError ? (
          <ErrorAlert what="the site" />
        ) : isPending ? (
          <LoadingRows />
        ) : (
          <SensitivityCard key={site.id} site={site} />
        )}
      </PageBody>
    </>
  );
}
