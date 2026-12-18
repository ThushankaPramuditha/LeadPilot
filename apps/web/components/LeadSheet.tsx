"use client";

import { ExternalLink, FileSearch, MessageSquare } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { EmptyState } from "@/components/EmptyState";
import { LeadFields, LeadTimeline } from "@/components/LeadSections";
import { MessageSetView } from "@/components/MessageSetView";
import { ResearchBrief } from "@/components/ResearchBrief";
import { StatusBadge } from "@/components/StatusBadge";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, ApiError, type LeadDetail } from "@/lib/api/client";
import { fullName } from "@/lib/format";

/** Right-side sheet for one lead (DESIGN.md §8, Leads): Overview · Research · Messages · Activity. */
export function LeadSheet({ leadId, onClose }: { leadId: string | null; onClose: () => void }) {
  const [lead, setLead] = useState<LeadDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState("overview");

  useEffect(() => {
    if (!leadId) return;
    let live = true;
    setLead(null);
    setError(null);
    setTab("overview");
    api
      .getLead(leadId)
      .then((l) => live && setLead(l))
      .catch((e) => live && setError(e instanceof ApiError ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [leadId]);

  return (
    <Sheet open={leadId !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="gap-0">
        <SheetHeader className="border-b border-border">
          <SheetTitle>{lead ? fullName(lead) : "Lead"}</SheetTitle>
          <SheetDescription asChild>
            <div className="flex flex-wrap items-center gap-2">
              {lead && <StatusBadge status={lead.status} />}
              <span>
                {lead
                  ? [lead.title, lead.company_name].filter(Boolean).join(" · ")
                  : error
                    ? ""
                    : "Loading…"}
              </span>
            </div>
          </SheetDescription>
        </SheetHeader>

        <div className="flex-1 overflow-y-auto p-6">
          {error && <p className="error">{error}</p>}
          {lead && (
            <Tabs value={tab} onValueChange={setTab}>
              <TabsList>
                <TabsTrigger value="overview">Overview</TabsTrigger>
                <TabsTrigger value="research">Research brief</TabsTrigger>
                <TabsTrigger value="messages">Messages</TabsTrigger>
                <TabsTrigger value="activity">Activity</TabsTrigger>
              </TabsList>
              <TabsContent value="overview">
                <LeadFields lead={lead} />
              </TabsContent>
              <TabsContent value="research">
                {lead.research ? (
                  <ResearchBrief research={lead.research} />
                ) : (
                  <EmptyState icon={FileSearch} title="Not researched yet" hint="Qualified leads are researched automatically." />
                )}
              </TabsContent>
              <TabsContent value="messages">
                {lead.messages[0] ? (
                  <>
                    <MessageSetView set={lead.messages[0]} />
                    {lead.messages.length > 1 && (
                      <p className="small muted">
                        {lead.messages.length - 1} earlier version(s) kept for the record.
                      </p>
                    )}
                  </>
                ) : (
                  <EmptyState icon={MessageSquare} title="No messages yet" hint="Messages are written once the lead is researched." />
                )}
              </TabsContent>
              <TabsContent value="activity">
                <LeadTimeline lead={lead} />
              </TabsContent>
            </Tabs>
          )}
        </div>

        {leadId && (
          <SheetFooter>
            <Button asChild variant="secondary">
              <Link href={`/leads/${leadId}`}>
                <ExternalLink aria-hidden />
                Open full page
              </Link>
            </Button>
          </SheetFooter>
        )}
      </SheetContent>
    </Sheet>
  );
}
