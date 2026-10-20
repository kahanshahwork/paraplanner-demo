# ParaIQ — Remote removal: draft clause for your lawyer

**This is a draft for a lawyer to review. It is not legal advice and has not been approved by anyone. Do not use the remote-removal button on a client's PC until a lawyer has approved the wording and it is in a signed agreement with that client.**

**(0.7.19) This draft describes the OLD mechanism and no longer matches the software.** The update service this draft was written against — a separate background program installed with ParaIQ, running as the Windows SYSTEM account, polling every four hours, able to install updates and repairs as well as remove the app — was deleted in 0.7.18 and nothing like it exists any more. 0.7.19 brings back ONLY the removal part, rebuilt narrower and differently, from scratch:

- **No separate service.** There is nothing running with elevated privileges and nothing polling on its own schedule outside the app. The already-running ParaIQ process checks for a removal order every two minutes (`POLL_SECONDS` in `backend/app/services/removal.py`) as one more thing it already does, same as it already checks in for licence and settings updates.
- **Removal only — never updates, never repairs, never arbitrary code.** The signed order can do exactly one thing: tell the app to run ParaIQ's OWN already-installed, already-trusted uninstaller. It cannot push a new file, a patch, or a command. This is the main thing that makes the new version safer than the one this clause describes.
- **A different UI flow.** There is no "type the firm name and REMOVE" box and no on-screen agreement checkbox any more — see the admin panel's PCs tab instead (a Send button, a confirmation that requires retyping the PC's own hostname, and an expiry you choose). The panel does not yet ask for or record which agreement/clause authorises a given removal, which section 7 of "Questions for the lawyer" below says it should.
- **Expiry is per order, up to 8 days**, not a fixed 14. The owner sets it (from a dropdown) each time a removal is sent.
- **The data folder guarantee is unchanged** and still true: removal runs the ordinary uninstaller, which has never touched `C:\ProgramData\...\data` (see `CurUninstallStepChanged` in `installer/paraplanner.iss`), and the PC is left a plain-text notice explaining what happened and why.

None of this changes the legal analysis below — removing software from somebody else's computer without their agreement is the same problem whichever mechanism does the removing — but **"What ParaIQ actually does" needs rewriting before this goes to a lawyer**, and point 7 under "Questions for the lawyer" (what record is kept, and that the panel does not yet capture the agreement/clause reference) needs an answer before the feature is actually used on a client, not only before the clause is signed.

## Why this exists

ParaIQ can be removed from a client's PC from your admin panel (Updates → the PC → Remove). It is signed, it names one PC, and it needs the firm's name and the word REMOVE. Technically that is safe. **Legally** it is a different matter: deleting software from somebody else's computer, without their agreement, can be treated as unauthorised access to or damage of a computer (the Information Technology Act, 2000, sections 43 and 66 are the ones usually mentioned) and as a breach of contract. The protection is not a stronger button; it is a signed clause saying the firm agrees to it, in the situations you list.

From 0.7.17 the admin panel will not sign a removal until you tick "my signed agreement allows this" and write which agreement and clause. That reference is written into the signed order, so it also shows in the PC's own update log. The panel cannot check that the agreement really says so; that is on you and your lawyer.

## What ParaIQ actually does (so the clause matches the software)

Say exactly this to the lawyer; the clause must not promise less or more than it does.

- **Update service.** A small program installed with ParaIQ, running in the background on the client's PC with high privileges (as the Windows SYSTEM account). It checks with your server at start-up and about every four hours.
- **Updates and repairs.** It downloads a new version or a repair, checks it against a signature made with a private key only you hold, and installs it. It waits until nobody is running a job, for up to 48 hours.
- **Removal.** On a signed removal order it stops ParaIQ, runs ParaIQ's own uninstaller and deletes the program files. **It does not delete the firm's data folder** (cases, documents, settings). Removal orders are valid for 14 days.
- **What it never does.** It never reads, copies or sends the contents of cases or documents. It reports the version, health and the state of the update service, as the privacy policy says.
- **The kill switch.** Separately, you can disable a licence from the panel (for example for non-payment); ParaIQ then stops working until it is re-enabled. This is not the same as removal, and the lawyer may want it in the clause too.
- **Control.** Every order is signed by you; a copy of ParaIQ will ignore any order that is not. Orders can be cancelled before the PC picks them up.

## Draft clause (to be reworded by a lawyer)

> **[n]. Updates, support access and removal of the Software**
>
> **[n].1 Update service.** The Client agrees that the Software includes an update service which runs in the background on each computer on which the Software is installed, with the access rights needed to install, repair and remove the Software. The Client authorises the Owner to use it, remotely, to (a) install updates and security fixes; (b) repair the Software; and (c) remove the Software as set out below.
>
> **[n].2 What the update service will not do.** The update service will not read, copy, transmit or alter the Client's client files, case files, documents or other data, which remain the Client's property. It reports only the Software's version, its working state and that of the update service itself.
>
> **[n].3 Removal.** The Owner may remove the Software from any or all of the computers on which it is installed, by remote instruction, if: (a) the licence has ended or been terminated for any reason; (b) the Client has failed to pay any amount due for more than [__] days after written notice; (c) the Client has materially breached these terms, including the copyright and confidentiality terms, and has not remedied the breach within [__] days of written notice; or (d) the Client has asked the Owner to do so.
>
> **[n].4 Notice.** Except where the Client asks for removal or the breach cannot be remedied, the Owner will give the Client at least [__] days' written notice, to [the Client's email address for notices], before removing the Software under [n].3(b) or (c).
>
> **[n].5 After removal.** Removal deletes the Software's program files only. It does not delete the Client's data folder, which stays on the Client's computers. The Client is responsible for its own backups. The Owner will, on request, help the Client export its data in a usable form for [__] days after removal.
>
> **[n].6 Consent and authority.** The Client confirms that it is entitled to authorise the above on each computer on which the Software is installed, including computers owned or controlled by its employees or contractors, and will obtain any consent that is needed from them.
>
> **[n].7 No other access.** The Owner will not otherwise remotely access the Client's computers without the Client's request or consent.
>
> **[n].8 Disabling the licence.** The Client agrees that the Owner may disable the Software's licence remotely in the circumstances in [n].3, in which case the Software will stop working until the licence is restored.

## Questions for the lawyer

1. Is this enough consent under the IT Act (and any other law that applies) for removal and for the background update service? Is separate written consent per computer needed (for example for staff laptops the firm does not own)?
2. Should notice before removal be mandatory in every case except the client's own request? What notice period is reasonable?
3. Is deleting program files while keeping the data folder the right line to draw? What should happen to data on a PC after removal?
4. Should the licence "kill switch" and removal be separate clauses, with separate triggers?
5. Does the privacy policy need a sentence about the update service, and does your data-protection obligation (the Digital Personal Data Protection Act, 2023) change what is said about it?
6. How should the clause treat a client who is a firm with several offices, or an individual practitioner?
7. What record should be kept of each removal (who, when, which clause), and for how long? ParaIQ already writes the reference you type into the signed order and the PC's log.

## What to do once the lawyer has approved it

1. Put the approved clause into your client agreement (and the terms the client accepts inside ParaIQ, if the lawyer wants it there too: that text lives in `ParaIQ-Global-Context.md` under "Terms", and changing it makes every firm accept it again on next sign-in).
2. Keep a copy of each client's signed agreement where you can find the clause number quickly.
3. When removing: open the PC in Updates, press Remove, type the firm name and REMOVE, tick the agreement box, and write the agreement and clause (for example "Services Agreement 12 Mar 2026, clause [n].3(b)").
