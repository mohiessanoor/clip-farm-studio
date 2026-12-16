"""The named queues the till pushes and the workers pop."""

QUEUE_NAME = "studio"

# Upload tickets ride their own queue so the upload worker never pops a cook job.
UPLOAD_QUEUE_NAME = "studio-upload"

SERIALIZER = "json"
