# Query coverage

The registry contains 51 disabled queries: 15 organizational-context queries and
three queries in each of 12 information families. Every query fits the current
five-word collector limit. Pilot mode still runs only q001. Set collection dates
and enable a balanced subset before a configured collection run.

A query family describes the search, not the information actually present in a
finding. Never use query families or redaction categories as ground-truth labels.
The classifier now recognizes 12 information categories as keyword hints and
handles personal-information advertisements. A hint is not a verified finding.
Review categories, source type, and confidence explicitly before using metrics.

| Family | Queries |
|---|---|
| emails | email address leak announcement; email database sale listing; exposed email addresses discussion |
| passwords | password leak announcement; stolen credentials sale listing; exposed login credentials discussion |
| payment_cards | payment card leak announcement; credit card data sale; stolen card details discussion |
| banking | bank account data leak; banking records sale listing; exposed financial records discussion |
| government_ids | passport data leak announcement; identity documents sale listing; national identification data exposure |
| health_records | patient records leak announcement; medical records sale listing; exposed health information discussion |
| contact_details | phone number leak announcement; home address data sale; exposed contact details discussion |
| corporate_documents | internal documents leak announcement; confidential company documents sale; exposed employee records discussion |
| source_code | source code leak announcement; proprietary source code sale; exposed software repository discussion |
| api_secrets | API key exposure announcement; access token leak discussion; cloud credentials sale listing |
| browsing_activity | browsing history leak announcement; browser history data sale; exposed search history discussion |
| location_data | location data leak announcement; geolocation data sale listing; exposed GPS records discussion |

For comparison, use the same number of queries and result cap per information
family, record engine failures, and deduplicate URLs across queries before
calculating page-level percentages. Report organizational-context queries
separately or account for their larger number. Multiple labels can make category
percentages sum to more than 100%. Do not describe this convenience sample as a
representative measurement of the entire dark web.
