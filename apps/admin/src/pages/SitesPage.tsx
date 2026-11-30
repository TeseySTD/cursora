import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { ErrorAlert, LoadingRows } from "@/components/QueryState";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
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
    <Card>
      <CardHeader>
        <CardTitle>Sites</CardTitle>
        <CardDescription>Sites protected by Cursora and their site keys.</CardDescription>
      </CardHeader>
      <CardContent>
        {isPending ? (
          <LoadingRows />
        ) : isError ? (
          <ErrorAlert what="sites" />
        ) : sites.length === 0 ? (
          <p className="text-muted-foreground text-sm">No sites yet.</p>
        ) : (
          <Table>
            <TableHeader>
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
                    <code className="text-xs">{site.site_key}</code>
                  </TableCell>
                  <TableCell className="tabular-nums">{site.sensitivity}</TableCell>
                  <TableCell className="text-right">
                    <Link
                      to={`/sites/${site.id}`}
                      className="text-primary underline-offset-4 hover:underline"
                      aria-label={`Settings for ${site.name}`}
                    >
                      Settings
                    </Link>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
