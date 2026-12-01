import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { PageBody, PageHeader } from "@/components/PageHeader";
import { ErrorAlert, LoadingRows } from "@/components/QueryState";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { sitesQuery } from "@/lib/queries";

export function SitesPage() {
  const { data: sites, isPending, isError } = useQuery(sitesQuery());

  return (
    <>
      <PageHeader title="Sites" description="Sites protected by Cursora and their site keys." />
      <PageBody>
        <Card>
          {sites && sites.length > 0 && (
            <CardHeader>
              <CardTitle className="font-semibold">
                {sites.length === 1 ? "1 site" : `${sites.length} sites`}
              </CardTitle>
            </CardHeader>
          )}
          <CardContent>
            {isPending ? (
              <LoadingRows />
            ) : isError ? (
              <ErrorAlert what="sites" />
            ) : sites.length === 0 ? (
              <p className="text-muted-foreground text-sm">No sites yet.</p>
            ) : (
              <div className="overflow-hidden rounded-lg border">
                <Table>
                  <TableHeader className="bg-muted">
                    <TableRow>
                      <TableHead>Name</TableHead>
                      <TableHead>Site key</TableHead>
                      <TableHead>Sensitivity</TableHead>
                      <TableHead className="text-right">Settings</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {sites.map((site) => (
                      <TableRow key={site.id}>
                        <TableCell className="font-medium">{site.name}</TableCell>
                        <TableCell>
                          <code className="bg-muted rounded px-1.5 py-0.5 text-xs">
                            {site.site_key}
                          </code>
                        </TableCell>
                        <TableCell className="tabular-nums">{site.sensitivity}</TableCell>
                        <TableCell className="text-right">
                          <Link
                            to={`/sites/${site.id}`}
                            className="bg-primary text-primary-foreground rounded-md px-3 py-1.5 text-xs font-medium hover:opacity-90"
                            aria-label={`Settings for ${site.name}`}
                          >
                            Settings
                          </Link>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            )}
          </CardContent>
        </Card>
      </PageBody>
    </>
  );
}
