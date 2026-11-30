import type { SiteResponse } from "@cursora/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router";
import { toast } from "sonner";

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

  return (
    <Card className="max-w-xl">
      <CardHeader>
        <CardTitle>{site.name}</CardTitle>
        <CardDescription>
          Site key: <code>{site.site_key}</code>
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex items-center justify-between">
          <Label id="sensitivity-label">Sensitivity</Label>
          <span className="text-sm tabular-nums" data-testid="sensitivity-value">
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
        <p className="text-muted-foreground text-sm" data-testid="sensitivity-hint">
          Challenge from a risk score of {formatPercent(challengeAt)}, block from{" "}
          {formatPercent(blockAt)}.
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

  if (!valid || isError) return <ErrorAlert what="the site" />;
  if (isPending) return <LoadingRows />;
  return <SensitivityCard key={site.id} site={site} />;
}
