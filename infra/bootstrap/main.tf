# Run once by a person with admin rights. Creates what GitHub Actions needs to deploy the rest:
# the Terraform state bucket, the OIDC provider and the deploy role.

terraform {
  required_version = ">= 1.11"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "reqtrail" }
  }
}

data "aws_caller_identity" "current" {}

locals {
  account = data.aws_caller_identity.current.account_id
}

resource "aws_s3_bucket" "state" {
  bucket = "reqtrail-tfstate-${local.account}"
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "deploy" {
  name = "reqtrail-deploy"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "${var.github_subject_prefix}:ref:refs/heads/main"
        }
      }
    }]
  })
}

# The most any role created by the deploy role can ever do.
resource "aws_iam_policy" "boundary" {
  name = "reqtrail-boundary"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"]
        Resource = [
          "arn:aws:s3:::reqtrail-raw-${local.account}",
          "arn:aws:s3:::reqtrail-raw-${local.account}/*",
          "arn:aws:s3:::reqtrail-public-${local.account}",
          "arn:aws:s3:::reqtrail-public-${local.account}/*",
        ]
      },
      {
        Effect   = "Allow"
        Action   = "lambda:InvokeFunction"
        Resource = "arn:aws:lambda:${var.region}:${local.account}:function:reqtrail-*"
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:${var.region}:${local.account}:log-group:/aws/lambda/reqtrail-*"
      },
    ]
  })
}

resource "aws_iam_role_policy" "deploy" {
  name = "deploy"
  role = aws_iam_role.deploy.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "Buckets"
        Effect   = "Allow"
        Action   = "s3:*"
        Resource = ["arn:aws:s3:::reqtrail-*-${local.account}", "arn:aws:s3:::reqtrail-*-${local.account}/*"]
      },
      {
        Sid    = "NamedResources"
        Effect = "Allow"
        Action = ["lambda:*", "ecr:*", "scheduler:*", "sns:*", "cloudwatch:*", "logs:*", "budgets:*"]
        Resource = [
          "arn:aws:lambda:${var.region}:${local.account}:function:reqtrail-*",
          "arn:aws:ecr:${var.region}:${local.account}:repository/reqtrail",
          "arn:aws:scheduler:${var.region}:${local.account}:schedule/default/reqtrail-*",
          "arn:aws:sns:${var.region}:${local.account}:reqtrail-*",
          "arn:aws:cloudwatch:${var.region}:${local.account}:alarm:reqtrail-*",
          "arn:aws:logs:${var.region}:${local.account}:log-group:/aws/lambda/reqtrail-*",
          "arn:aws:budgets::${local.account}:budget/reqtrail-*",
        ]
      },
      {
        # These services name resources with generated IDs, or have list calls without a resource.
        Sid    = "UnnamedResources"
        Effect = "Allow"
        Action = [
          "apigateway:*", "cloudfront:*", "ecr:GetAuthorizationToken",
          "logs:DescribeLogGroups", "cloudwatch:DescribeAlarms", "sns:GetSubscriptionAttributes",
          "sns:Unsubscribe",
        ]
        Resource = "*"
      },
      {
        Sid      = "CreateRolesInsideTheBoundary"
        Effect   = "Allow"
        Action   = ["iam:CreateRole", "iam:PutRolePolicy", "iam:PutRolePermissionsBoundary"]
        Resource = "arn:aws:iam::${local.account}:role/reqtrail-app-*"
        Condition = {
          StringEquals = { "iam:PermissionsBoundary" = aws_iam_policy.boundary.arn }
        }
      },
      {
        Sid    = "ManageRoles"
        Effect = "Allow"
        Action = [
          "iam:GetRole", "iam:DeleteRole", "iam:TagRole", "iam:UntagRole", "iam:UpdateRole",
          "iam:UpdateAssumeRolePolicy", "iam:GetRolePolicy", "iam:DeleteRolePolicy",
          "iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:ListInstanceProfilesForRole",
        ]
        Resource = "arn:aws:iam::${local.account}:role/reqtrail-app-*"
      },
      {
        Sid      = "PassRoles"
        Effect   = "Allow"
        Action   = "iam:PassRole"
        Resource = "arn:aws:iam::${local.account}:role/reqtrail-app-*"
        Condition = {
          StringEquals = { "iam:PassedToService" = ["lambda.amazonaws.com", "scheduler.amazonaws.com"] }
        }
      },
      {
        # API Gateway and CloudFront create their service-linked roles on first use.
        Sid      = "ServiceLinkedRoles"
        Effect   = "Allow"
        Action   = "iam:CreateServiceLinkedRole"
        Resource = "arn:aws:iam::${local.account}:role/aws-service-role/ops.apigateway.amazonaws.com/*"
      },
    ]
  })
}

variable "region" {
  type    = string
  default = "us-east-2"
}

variable "github_subject_prefix" {
  description = "From: gh api repos/OWNER/REPO/actions/oidc/customization/sub"
  type        = string
  default     = "repo:dannyc7765@135759578/reqtrail@1507361640"
}

output "github_variables" {
  description = "Set these as GitHub Actions repository variables."
  value = {
    AWS_DEPLOY_ROLE_ARN = aws_iam_role.deploy.arn
    AWS_REGION          = var.region
    TF_STATE_BUCKET     = aws_s3_bucket.state.bucket
  }
}
