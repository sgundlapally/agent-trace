# Optional custom domain whose DNS is managed outside AWS.
# 1. Set `domain` and apply. Add the `certificate_record` output at your DNS host.
# 2. Set `attach_domain = true` and apply. Point the domain at `cloudfront_host`.

variable "domain" {
  type    = string
  default = ""
}

variable "attach_domain" {
  type    = bool
  default = false
}

locals {
  use_domain = var.domain != "" && var.attach_domain
}

resource "aws_acm_certificate" "site" {
  count             = var.domain != "" ? 1 : 0
  domain_name       = var.domain
  validation_method = "DNS"
  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_acm_certificate_validation" "site" {
  count           = local.use_domain ? 1 : 0
  certificate_arn = aws_acm_certificate.site[0].arn
}

output "certificate_record" {
  value = [for c in aws_acm_certificate.site : [for o in c.domain_validation_options : {
    type = o.resource_record_type, name = o.resource_record_name, value = o.resource_record_value
  }]]
}

output "cloudfront_host" {
  value = aws_cloudfront_distribution.site.domain_name
}
