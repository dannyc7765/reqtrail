locals {
  raw    = aws_s3_bucket.raw.arn
  public = aws_s3_bucket.public.arn

  functions = {
    ingest = {
      timeout = 900
      memory  = 512
      disk    = 512
      env = {
        REQTRAIL_RAW_STORE   = "s3://${aws_s3_bucket.raw.bucket}"
        REQTRAIL_CONTACT_URL = var.contact_url
      }
      # Without ListBucket, S3 answers 403 instead of 404 for a missing key.
      access = [
        { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject"], Resource = ["${local.raw}/raw/*"] },
        { Effect = "Allow", Action = ["s3:ListBucket"], Resource = [local.raw] },
        { Effect = "Allow", Action = ["lambda:InvokeFunction"], Resource = [local.transform_arn] },
      ]
    }
    transform = {
      timeout = 900
      memory  = 3008
      disk    = 10240
      env = {
        REQTRAIL_RAW_STORE     = "s3://${aws_s3_bucket.raw.bucket}"
        REQTRAIL_PUBLIC_STORE  = "s3://${aws_s3_bucket.public.bucket}"
        REQTRAIL_DUCKDB_MEMORY = "2GB"
        REQTRAIL_DBT_THREADS   = "2"
      }
      access = [
        { Effect = "Allow", Action = ["s3:GetObject"], Resource = ["${local.raw}/raw/*"] },
        { Effect = "Allow", Action = ["s3:PutObject", "s3:DeleteObject"], Resource = ["${local.public}/*"] },
        { Effect = "Allow", Action = ["s3:GetObject"], Resource = ["${local.public}/data/manifest.json"] },
        { Effect = "Allow", Action = ["s3:ListBucket"], Resource = [local.raw, local.public] },
      ]
    }
    api = {
      timeout = 15
      memory  = 1024
      disk    = 512
      env = {
        REQTRAIL_PUBLIC_STORE  = "s3://${aws_s3_bucket.public.bucket}"
        REQTRAIL_ORIGIN_SECRET = random_password.origin.result
      }
      access = [
        { Effect = "Allow", Action = ["s3:GetObject"], Resource = ["${local.public}/data/*"] },
        { Effect = "Allow", Action = ["s3:ListBucket"], Resource = [local.public] },
      ]
    }
  }
  # Written out because the ingest policy would otherwise depend on the function map itself.
  transform_arn = "arn:aws:lambda:${var.region}:${local.account}:function:reqtrail-transform"
}

resource "aws_iam_role" "function" {
  for_each             = local.functions
  name                 = "reqtrail-app-${each.key}"
  permissions_boundary = local.boundary
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "function" {
  for_each = local.functions
  name     = "access"
  role     = aws_iam_role.function[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(each.value.access, [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = ["${aws_cloudwatch_log_group.function[each.key].arn}:*"]
    }])
  })
}

resource "aws_cloudwatch_log_group" "function" {
  for_each          = local.functions
  name              = "/aws/lambda/reqtrail-${each.key}"
  retention_in_days = 30
}

resource "aws_lambda_function" "function" {
  for_each      = local.functions
  function_name = "reqtrail-${each.key}"
  role          = aws_iam_role.function[each.key].arn
  package_type  = "Image"
  image_uri     = "${aws_ecr_repository.app.repository_url}:${var.image_tag}"
  timeout       = each.value.timeout
  memory_size   = each.value.memory
  image_config {
    command = ["reqtrail.handlers.${each.key}_handler"]
  }
  ephemeral_storage {
    size = each.value.disk
  }
  environment {
    variables = each.value.env
  }
  depends_on = [aws_iam_role_policy.function]
}

# Daily: schedule -> ingest -> (on success) transform.
resource "aws_iam_role" "scheduler" {
  name                 = "reqtrail-app-scheduler"
  permissions_boundary = local.boundary
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "scheduler.amazonaws.com" }
      Condition = { StringEquals = { "aws:SourceAccount" = local.account } }
    }]
  })
}

resource "aws_iam_role_policy" "scheduler" {
  name = "invoke-ingest"
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "lambda:InvokeFunction"
      Resource = aws_lambda_function.function["ingest"].arn
    }]
  })
}

resource "aws_scheduler_schedule" "daily" {
  name                = "reqtrail-daily"
  schedule_expression = var.schedule
  flexible_time_window {
    mode = "OFF"
  }
  target {
    arn      = aws_lambda_function.function["ingest"].arn
    role_arn = aws_iam_role.scheduler.arn
    input    = "{}"
  }
  depends_on = [aws_iam_role_policy.scheduler]
}

# The transform raises after publishing when a source is down, so a retry would only repeat the
# work and delete the previous build too early. The next daily run rebuilds everything anyway.
resource "aws_lambda_function_event_invoke_config" "transform" {
  function_name          = aws_lambda_function.function["transform"].function_name
  maximum_retry_attempts = 0
}

resource "aws_lambda_function_event_invoke_config" "ingest" {
  function_name          = aws_lambda_function.function["ingest"].function_name
  maximum_retry_attempts = 2
  destination_config {
    on_success {
      destination = aws_lambda_function.function["transform"].arn
    }
  }
}
