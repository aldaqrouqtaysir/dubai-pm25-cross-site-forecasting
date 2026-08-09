# Data Attribution

## Frozen metadata finding

The study data were accessed through the OpenAQ API v3. The frozen provenance
metadata records AirGradient as the provider for each of the four retained
streams and records one effective licence for each stream: `CC BY 4.0`, OpenAQ
licence ID `41`.

| Study stream | Provider | Frozen attribution name | Frozen licence | Attribution required | Redistribution allowed | Modification allowed |
| --- | --- | --- | --- | --- | --- | --- |
| Dubai Motor City | AirGradient | Akis | CC BY 4.0, ID 41 | Yes | Yes | Yes |
| Serena | AirGradient | Scottyboi | CC BY 4.0, ID 41 | Yes | Yes | Yes |
| Dubai Silicon Oasis | AirGradient | AirGradient | CC BY 4.0, ID 41 | Yes | Yes | Yes |
| The Greens | AirGradient | AirGradient | CC BY 4.0, ID 41 | Yes | Yes | Yes |

OpenAQ's current licence documentation describes ID 41 as requiring
attribution while allowing redistribution and modification. The official
[CC BY 4.0 deed](https://creativecommons.org/licenses/by/4.0/) permits sharing
and adaptation subject to appropriate credit, a licence link, and an indication
of changes.

## Attribution statement

Data were accessed through [OpenAQ](https://openaq.org/), with AirGradient
recorded as the underlying provider in the frozen metadata. The frozen licence
records attribute Dubai Motor City to Akis, Serena to Scottyboi, and Dubai
Silicon Oasis and The Greens to AirGradient. Each record is CC BY 4.0, OpenAQ
licence ID 41. Users must also follow the current [OpenAQ terms of
use](https://docs.openaq.org/about/terms) and
[OpenAQ licence documentation](https://docs.openaq.org/resources/licenses).

## Attribution-field boundary

The names above are reproduced because they appear in the frozen
licence-specific `attribution_name` fields. They are not inferred from the
separate owner records, which are not reproduced here. No licence-specific
attribution URL was recorded for any of the four streams.

## Redistribution boundary

This repository does not redistribute measurement rows, raw API responses,
processed observations, or row-level predictions. Aggregate tables and figures
remain subject to the repository's unresolved release and licensing review.

Later OpenAQ retrievals may carry different provider or licence metadata.
Anyone retrieving data independently must inspect and follow the licences and
attribution fields returned for their own retrieval.
