variable "region" {
  type    = string
  default = "us-east-1"
}

variable "image_tag" {
  description = "Tag of the container image in ECR."
  type        = string
}

variable "alert_email" {
  description = "Receives failure alarms and budget alerts."
  type        = string
  sensitive   = true
}

variable "contact_url" {
  description = "Link in the User-Agent where job boards can read what this bot is. Empty for none."
  type        = string
  default     = ""
}

variable "schedule" {
  description = "When to take the daily snapshot, in UTC."
  type        = string
  default     = "cron(0 10 * * ? *)"
}
