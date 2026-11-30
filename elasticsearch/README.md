# Log storage

Logstash tails the application's newline-delimited JSON file and indexes records into `lab-events`. Match `trace_id` to the Jaeger trace. The single-node setting and loopback-only port are for local lab use. Logstash replays existing events on restart in this example.
