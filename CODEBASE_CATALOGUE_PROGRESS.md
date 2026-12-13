# Customer application catalogue

The catalogue targets 40 local customer applications including Juniper Cake Studio. Each source is stored as a standalone Git bundle and pinned to the commit used for independent review. Gauge support for local bundles is deferred.

The three batches cover open-source applications, framework-based merchants and SaaS products, and original small-business applications. Entries below have been reviewed and integrated.

| Application | Business category | Technology | Origin | Status | Source and pin | Independent review | Expected events | Outstanding work |
|---|---|---|---|---|---|---|---|---|
| Juniper Cake Studio | Lead generation | Flask, SQLite, server-rendered HTML | Custom-developed | Pinned and integrated | [Local Git bundle](codebase-source/custom-cake-studio.bundle) · `ab5dab44b664b905f890dc4ecb21ee4f99a010a1` | Independently reviewed against pinned source | Browser pixel, Lead | |
| Clearpath Directory | Lead generation | fastapi | Framework-based | Pinned and integrated | [Local Git bundle](codebase-source/clearpath-directory.bundle) · `510b15e4e4e120dce6232dcbccdf64940295e0b3` | Independently reviewed against pinned source | Browser pixel, Lead | Source review. Email delivery Requires SMTP or the development outbox. Confirmation-link scanners can follow the same GET as a recipient. |
| Harbor Appointments | Booking and scheduling | go | Custom-developed | Pinned and integrated | [Local Git bundle](codebase-source/harbor-appointments.bundle) · `ddd934878e30576bdd590314f71b6406d3b770cd` | Independently reviewed against pinned source | Browser pixel, Schedule | Source review. Operator creates availability; the app does not send notifications. Go runtime was unavailable. |
