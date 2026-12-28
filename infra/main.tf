# Google Cloud side: a telemetry bucket and Cloud Composer (managed Airflow).
# Composer costs money for as long as it exists.
terraform {
  required_version = ">= 1.5"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0"
    }
  }
}

variable "project" {
  type = string
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "composer_image" {
  type        = string
  description = "A Composer image with Airflow 3; see `gcloud composer environments list-upgrades`."
}

variable "snowflake_service_account" {
  type        = string
  default     = ""
  description = "STORAGE_GCP_SERVICE_ACCOUNT from DESC INTEGRATION (see snowflake_setup.sql)."
}

provider "google" {
  project = var.project
  region  = var.region
}

resource "google_project_service" "apis" {
  for_each           = toset(["composer.googleapis.com", "storage.googleapis.com"])
  service            = each.key
  disable_on_destroy = false
}

resource "google_storage_bucket" "telemetry" {
  name                        = "${var.project}-fleetscope"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  lifecycle_rule {
    condition {
      age            = 90
      matches_prefix = ["telemetry/"]
    }
    action {
      type          = "SetStorageClass"
      storage_class = "COLDLINE"
    }
  }
}

resource "google_service_account" "pipeline" {
  account_id   = "fleetscope-pipeline"
  display_name = "FleetScope pipeline"
}

resource "google_project_iam_member" "composer_worker" {
  project = var.project
  role    = "roles/composer.worker"
  member  = google_service_account.pipeline.member
}

resource "google_storage_bucket_iam_member" "pipeline" {
  bucket = google_storage_bucket.telemetry.name
  role   = "roles/storage.objectAdmin"
  member = google_service_account.pipeline.member
}

resource "google_storage_bucket_iam_member" "snowflake" {
  for_each = var.snowflake_service_account == "" ? {} : {
    objects = "roles/storage.objectViewer"
    bucket  = "roles/storage.legacyBucketReader"
  }
  bucket = google_storage_bucket.telemetry.name
  role   = each.value
  member = "serviceAccount:${var.snowflake_service_account}"
}

resource "google_composer_environment" "airflow" {
  name   = "fleetscope"
  region = var.region

  config {
    software_config {
      image_version = var.composer_image
      env_variables = {
        FLEETSCOPE_DATA = "gs://${google_storage_bucket.telemetry.name}"
      }
    }
    node_config {
      service_account = google_service_account.pipeline.email
    }
  }

  depends_on = [google_project_service.apis, google_project_iam_member.composer_worker]
}

output "bucket" {
  value = google_storage_bucket.telemetry.url
}

output "dag_folder" {
  value = google_composer_environment.airflow.config[0].dag_gcs_prefix
}
