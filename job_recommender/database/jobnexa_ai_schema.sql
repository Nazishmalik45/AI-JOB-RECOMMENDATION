-- JobNexa AI: MySQL / MariaDB database structure (39 tables).
-- You do NOT need to import this: the app creates the database and tables itself on first start.
-- It is here to show the design, or to create the database by hand in phpMyAdmin (Import tab).

/*M!999999\- enable the sandbox mode */ 

/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!40101 SET NAMES utf8mb4 */;
/*!40103 SET @OLD_TIME_ZONE=@@TIME_ZONE */;
/*!40103 SET TIME_ZONE='+00:00' */;
/*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;
/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;
/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;
/*!40111 SET @OLD_SQL_NOTES=@@SQL_NOTES, SQL_NOTES=0 */;

CREATE DATABASE IF NOT EXISTS `jobnexa_ai` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

USE `jobnexa_ai`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `ai_insights` (
  `cache_key` varchar(255) NOT NULL,
  `purpose` text NOT NULL,
  `text` text NOT NULL,
  `model` text NOT NULL DEFAULT '',
  `created_at` text NOT NULL,
  PRIMARY KEY (`cache_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `ai_logs` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `purpose` text NOT NULL,
  `model` text NOT NULL DEFAULT '',
  `ok` int(11) NOT NULL DEFAULT 1,
  `cached` int(11) NOT NULL DEFAULT 0,
  `duration_ms` int(11) NOT NULL DEFAULT 0,
  `error` text NOT NULL DEFAULT '',
  `created_at` text NOT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_ai_logs_time` (`created_at`(100))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `application_history` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `source` text NOT NULL CHECK (`source` in ('internal','external')),
  `ref_id` int(11) NOT NULL,
  `status` text NOT NULL,
  `note` text NOT NULL DEFAULT '',
  `changed_by` text NOT NULL DEFAULT 'seeker',
  `created_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  PRIMARY KEY (`id`),
  KEY `user_id` (`user_id`),
  KEY `idx_app_history` (`source`(100),`ref_id`),
  CONSTRAINT `application_history_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `application_matches` (
  `application_id` int(11) NOT NULL,
  `score` double NOT NULL,
  `details` text NOT NULL DEFAULT '{}',
  `signature` text NOT NULL,
  `computed_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`application_id`),
  CONSTRAINT `application_matches_ibfk_1` FOREIGN KEY (`application_id`) REFERENCES `applications` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `application_notes` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `application_id` int(11) NOT NULL,
  `recruiter_id` int(11) NOT NULL,
  `note` text NOT NULL,
  `created_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  KEY `recruiter_id` (`recruiter_id`),
  KEY `idx_app_notes` (`application_id`),
  CONSTRAINT `application_notes_ibfk_1` FOREIGN KEY (`application_id`) REFERENCES `applications` (`id`) ON DELETE CASCADE,
  CONSTRAINT `application_notes_ibfk_2` FOREIGN KEY (`recruiter_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `applications` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `job_id` int(11) NOT NULL,
  `status` text NOT NULL DEFAULT 'Applied',
  `resume_file` text NOT NULL DEFAULT '',
  `resume_name` text NOT NULL DEFAULT '',
  `interview_date` text NOT NULL DEFAULT '',
  `interview_info` text NOT NULL DEFAULT '',
  `notes` text NOT NULL DEFAULT '',
  `updated_at` text NOT NULL DEFAULT '',
  `hidden_by_seeker` int(11) NOT NULL DEFAULT 0,
  `applied_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  `interview_at` text NOT NULL DEFAULT '',
  `recruiter_notes` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  UNIQUE KEY `user_id` (`user_id`,`job_id`),
  KEY `idx_applications_job` (`job_id`,`status`(100)),
  KEY `idx_applications_user` (`user_id`),
  CONSTRAINT `applications_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE,
  CONSTRAINT `applications_ibfk_2` FOREIGN KEY (`job_id`) REFERENCES `jobs` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `config_changes` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `area` text NOT NULL,
  `item` text NOT NULL,
  `old_value` text NOT NULL DEFAULT '',
  `new_value` text NOT NULL DEFAULT '',
  `reason` text NOT NULL DEFAULT '',
  `version` int(11) NOT NULL DEFAULT 0,
  `changed_by` int(11) DEFAULT NULL,
  `created_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  KEY `changed_by` (`changed_by`),
  CONSTRAINT `config_changes_ibfk_1` FOREIGN KEY (`changed_by`) REFERENCES `users` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `educations` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `degree` text NOT NULL,
  `institute` text NOT NULL,
  `department` text NOT NULL DEFAULT '',
  `level` int(11) NOT NULL DEFAULT 2,
  `start_year` int(11) NOT NULL,
  `end_year` int(11) DEFAULT NULL,
  `is_current` int(11) NOT NULL DEFAULT 0,
  `grade` text NOT NULL DEFAULT '',
  `subjects` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  KEY `idx_educations_user` (`user_id`),
  CONSTRAINT `educations_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `experiences` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `title` text NOT NULL,
  `company` text NOT NULL,
  `employment_type` text NOT NULL DEFAULT 'Full-time',
  `start_date` text NOT NULL,
  `end_date` text DEFAULT NULL,
  `is_current` int(11) NOT NULL DEFAULT 0,
  `responsibilities` text NOT NULL DEFAULT '',
  `skills_used` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  KEY `idx_experiences_user` (`user_id`),
  CONSTRAINT `experiences_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `external_applications` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `job_title` text NOT NULL,
  `company` text NOT NULL DEFAULT '',
  `location` text NOT NULL DEFAULT '',
  `job_url` text NOT NULL DEFAULT '',
  `job_description` text NOT NULL DEFAULT '',
  `category` text NOT NULL DEFAULT '',
  `status` text NOT NULL DEFAULT 'Applied',
  `match_percent` double DEFAULT NULL,
  `resume_name` text NOT NULL DEFAULT '',
  `interview_date` text NOT NULL DEFAULT '',
  `interview_info` text NOT NULL DEFAULT '',
  `notes` text NOT NULL DEFAULT '',
  `applied_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  `updated_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  KEY `idx_ext_apps_user` (`user_id`),
  CONSTRAINT `external_applications_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `interviews` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `application_id` int(11) NOT NULL,
  `recruiter_id` int(11) NOT NULL,
  `scheduled_at` text NOT NULL,
  `duration_min` int(11) NOT NULL DEFAULT 30,
  `interview_type` text NOT NULL DEFAULT 'Online',
  `location` text NOT NULL DEFAULT '',
  `status` text NOT NULL DEFAULT 'Scheduled',
  `notes` text NOT NULL DEFAULT '',
  `message` text NOT NULL DEFAULT '',
  `notified_at` text NOT NULL DEFAULT '',
  `created_at` text NOT NULL DEFAULT '',
  `updated_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  KEY `idx_interviews_rec` (`recruiter_id`,`scheduled_at`(100)),
  KEY `idx_interviews_app` (`application_id`),
  CONSTRAINT `interviews_ibfk_1` FOREIGN KEY (`application_id`) REFERENCES `applications` (`id`) ON DELETE CASCADE,
  CONSTRAINT `interviews_ibfk_2` FOREIGN KEY (`recruiter_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `job_activity` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `recruiter_id` int(11) NOT NULL,
  `job_id` int(11) DEFAULT NULL,
  `action` text NOT NULL,
  `detail` text NOT NULL DEFAULT '',
  `created_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  PRIMARY KEY (`id`),
  KEY `job_id` (`job_id`),
  KEY `idx_job_activity_rec` (`recruiter_id`,`created_at`(100)),
  CONSTRAINT `job_activity_ibfk_1` FOREIGN KEY (`recruiter_id`) REFERENCES `users` (`id`) ON DELETE CASCADE,
  CONSTRAINT `job_activity_ibfk_2` FOREIGN KEY (`job_id`) REFERENCES `jobs` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `job_reports` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `job_id` int(11) NOT NULL,
  `user_id` int(11) DEFAULT NULL,
  `reason` text NOT NULL,
  `details` text NOT NULL DEFAULT '',
  `status` text NOT NULL DEFAULT 'Open',
  `admin_note` text NOT NULL DEFAULT '',
  `created_at` text NOT NULL,
  `resolved_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  KEY `job_id` (`job_id`),
  KEY `user_id` (`user_id`),
  KEY `idx_job_reports` (`status`(100),`job_id`),
  CONSTRAINT `job_reports_ibfk_1` FOREIGN KEY (`job_id`) REFERENCES `jobs` (`id`) ON DELETE CASCADE,
  CONSTRAINT `job_reports_ibfk_2` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `job_skills` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `job_id` int(11) NOT NULL,
  `name` varchar(255) NOT NULL,
  `importance` text NOT NULL DEFAULT 'Required',
  `proficiency` text NOT NULL DEFAULT 'Intermediate',
  `min_years` double DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `job_id` (`job_id`,`name`),
  KEY `idx_job_skills_job` (`job_id`),
  CONSTRAINT `job_skills_ibfk_1` FOREIGN KEY (`job_id`) REFERENCES `jobs` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=187 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `job_views` (
  `job_id` int(11) NOT NULL,
  `views` int(11) NOT NULL DEFAULT 0,
  `last_viewed_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`job_id`),
  CONSTRAINT `job_views_ibfk_1` FOREIGN KEY (`job_id`) REFERENCES `jobs` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `jobs` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `title` text NOT NULL,
  `category` text NOT NULL,
  `company` text NOT NULL DEFAULT '',
  `location` text NOT NULL DEFAULT '',
  `required_skills` text NOT NULL,
  `min_education` int(11) NOT NULL DEFAULT 2,
  `min_experience` double NOT NULL DEFAULT 0,
  `description` text NOT NULL DEFAULT '',
  `industry` text NOT NULL DEFAULT '',
  `work_mode` text NOT NULL DEFAULT 'On-site',
  `job_type` text NOT NULL DEFAULT 'Full-Time',
  `salary_min` int(11) NOT NULL DEFAULT 0,
  `salary_max` int(11) NOT NULL DEFAULT 0,
  `application_deadline` text NOT NULL DEFAULT '',
  `vacancies` int(11) NOT NULL DEFAULT 1,
  `experience_level` text NOT NULL DEFAULT '',
  `status` text NOT NULL DEFAULT 'published',
  `review_note` text NOT NULL DEFAULT '',
  `posted_by` int(11) DEFAULT NULL,
  `is_active` int(11) NOT NULL DEFAULT 1,
  `created_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  `submitted_at` text NOT NULL DEFAULT '',
  `published_at` text NOT NULL DEFAULT '',
  `updated_at` text NOT NULL DEFAULT '',
  `moderation_note` text NOT NULL DEFAULT '',
  `moderated_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  KEY `idx_jobs_owner` (`posted_by`,`status`(100)),
  CONSTRAINT `jobs_ibfk_1` FOREIGN KEY (`posted_by`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=42 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `learning_resources` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `title` varchar(255) NOT NULL,
  `skill` varchar(255) NOT NULL,
  `category` text NOT NULL,
  `resource_type` text NOT NULL DEFAULT 'Tutorial',
  `platform` text NOT NULL DEFAULT '',
  `description` text NOT NULL DEFAULT '',
  `difficulty` text NOT NULL DEFAULT 'Beginner',
  `duration` text NOT NULL DEFAULT '',
  `url` varchar(255) NOT NULL,
  `price_status` text NOT NULL DEFAULT 'Unknown',
  `topic` text NOT NULL DEFAULT '',
  `is_active` int(11) NOT NULL DEFAULT 1,
  `link_status` text NOT NULL DEFAULT 'Unchecked',
  `link_checked_at` text NOT NULL DEFAULT '',
  `admin_edited` int(11) NOT NULL DEFAULT 0,
  `updated_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  UNIQUE KEY `title` (`title`,`skill`,`url`),
  KEY `idx_learning_skill` (`skill`)
) ENGINE=InnoDB AUTO_INCREMENT=65 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `login_attempts` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `email` text NOT NULL,
  `ip` text NOT NULL,
  `attempted_at` text NOT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_login_attempts` (`email`(100),`ip`(100),`attempted_at`(100))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `messages` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` text NOT NULL,
  `email` text NOT NULL,
  `message` text NOT NULL,
  `subject` text NOT NULL DEFAULT '',
  `is_read` int(11) NOT NULL DEFAULT 0,
  `created_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  `category` text NOT NULL DEFAULT 'General Feedback',
  `status` text NOT NULL DEFAULT 'New',
  `reply_note` text NOT NULL DEFAULT '',
  `user_id` int(11) DEFAULT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `notification_prefs` (
  `user_id` int(11) NOT NULL,
  `kind` varchar(255) NOT NULL,
  `enabled` int(11) NOT NULL DEFAULT 1,
  PRIMARY KEY (`user_id`,`kind`),
  CONSTRAINT `notification_prefs_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `notifications` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `kind` text NOT NULL,
  `title` text NOT NULL,
  `body` text NOT NULL DEFAULT '',
  `link` text NOT NULL DEFAULT '',
  `dedupe_key` text NOT NULL DEFAULT '',
  `is_read` int(11) NOT NULL DEFAULT 0,
  `created_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  PRIMARY KEY (`id`),
  KEY `idx_notifications_user` (`user_id`,`is_read`,`created_at`(100)),
  CONSTRAINT `notifications_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `password_resets` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `token_hash` varchar(255) NOT NULL,
  `expires_at` text NOT NULL,
  `used` int(11) NOT NULL DEFAULT 0,
  `created_at` text NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `token_hash` (`token_hash`),
  KEY `user_id` (`user_id`),
  CONSTRAINT `password_resets_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `platform_settings` (
  `key` varchar(255) NOT NULL,
  `value` text NOT NULL,
  `updated_by` int(11) DEFAULT NULL,
  `updated_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`key`),
  KEY `updated_by` (`updated_by`),
  CONSTRAINT `platform_settings_ibfk_1` FOREIGN KEY (`updated_by`) REFERENCES `users` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `preferences` (
  `user_id` int(11) NOT NULL,
  `job_title` text NOT NULL DEFAULT '',
  `industry` text NOT NULL DEFAULT '',
  `location` text NOT NULL DEFAULT '',
  `work_modes` text NOT NULL DEFAULT '',
  `job_types` text NOT NULL DEFAULT '',
  `salary_min` int(11) NOT NULL DEFAULT 0,
  `salary_max` int(11) NOT NULL DEFAULT 0,
  `experience_level` text NOT NULL DEFAULT '',
  `goals` text NOT NULL DEFAULT '',
  `updated_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`user_id`),
  CONSTRAINT `preferences_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `profiles` (
  `user_id` int(11) NOT NULL,
  `headline` text NOT NULL DEFAULT '',
  `location` text NOT NULL DEFAULT '',
  `education` int(11) NOT NULL DEFAULT 2,
  `experience` double NOT NULL DEFAULT 0,
  `skills` text NOT NULL DEFAULT '',
  `interests` text NOT NULL DEFAULT '',
  `city` text NOT NULL DEFAULT '',
  `country` text NOT NULL DEFAULT '',
  `linkedin` text NOT NULL DEFAULT '',
  `github` text NOT NULL DEFAULT '',
  `portfolio` text NOT NULL DEFAULT '',
  `picture` text NOT NULL DEFAULT '',
  `resume_file` text NOT NULL DEFAULT '',
  `resume_name` text NOT NULL DEFAULT '',
  `resume_size` int(11) NOT NULL DEFAULT 0,
  `resume_uploaded_at` text NOT NULL DEFAULT '',
  `no_experience` int(11) NOT NULL DEFAULT 0,
  `updated_at` text NOT NULL DEFAULT '',
  `profile_visibility` text NOT NULL DEFAULT 'applied',
  `share_contact` int(11) NOT NULL DEFAULT 1,
  `share_links` int(11) NOT NULL DEFAULT 1,
  `share_picture` int(11) NOT NULL DEFAULT 1,
  `share_experience` int(11) NOT NULL DEFAULT 1,
  `share_projects` int(11) NOT NULL DEFAULT 1,
  `share_resume` int(11) NOT NULL DEFAULT 1,
  PRIMARY KEY (`user_id`),
  CONSTRAINT `profiles_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `projects` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `title` text NOT NULL,
  `description` text NOT NULL DEFAULT '',
  `technologies` text NOT NULL DEFAULT '',
  `project_url` text NOT NULL DEFAULT '',
  `github_url` text NOT NULL DEFAULT '',
  `duration` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  KEY `idx_projects_user` (`user_id`),
  CONSTRAINT `projects_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `rec_feedback` (
  `user_id` int(11) NOT NULL,
  `job_id` int(11) NOT NULL,
  `helpful` int(11) NOT NULL,
  `reason` text NOT NULL DEFAULT '',
  `match_percent` double NOT NULL DEFAULT 0,
  `created_at` text NOT NULL,
  PRIMARY KEY (`user_id`,`job_id`),
  KEY `job_id` (`job_id`),
  CONSTRAINT `rec_feedback_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE,
  CONSTRAINT `rec_feedback_ibfk_2` FOREIGN KEY (`job_id`) REFERENCES `jobs` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `rec_logs` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) DEFAULT NULL,
  `created_at` text NOT NULL,
  `reason` text NOT NULL DEFAULT '',
  `jobs_scored` int(11) NOT NULL DEFAULT 0,
  `top_score` double NOT NULL DEFAULT 0,
  `avg_score` double NOT NULL DEFAULT 0,
  `duration_ms` int(11) NOT NULL DEFAULT 0,
  `config_version` int(11) NOT NULL DEFAULT 0,
  `ok` int(11) NOT NULL DEFAULT 1,
  `error` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  KEY `user_id` (`user_id`),
  KEY `idx_rec_logs_time` (`created_at`(100)),
  CONSTRAINT `rec_logs_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `rec_results` (
  `user_id` int(11) NOT NULL,
  `job_id` int(11) NOT NULL,
  `match_percent` double NOT NULL,
  `details` text NOT NULL DEFAULT '{}',
  PRIMARY KEY (`user_id`,`job_id`),
  KEY `job_id` (`job_id`),
  CONSTRAINT `rec_results_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE,
  CONSTRAINT `rec_results_ibfk_2` FOREIGN KEY (`job_id`) REFERENCES `jobs` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `rec_runs` (
  `user_id` int(11) NOT NULL,
  `generated_at` text NOT NULL,
  `profile_hash` text NOT NULL,
  `jobs_hash` text NOT NULL,
  `max_job_id` int(11) NOT NULL DEFAULT 0,
  `job_count` int(11) NOT NULL DEFAULT 0,
  `reason` text NOT NULL DEFAULT '',
  `config_version` int(11) NOT NULL DEFAULT 0,
  PRIMARY KEY (`user_id`),
  CONSTRAINT `rec_runs_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `recruiter_profiles` (
  `user_id` int(11) NOT NULL,
  `company_name` text NOT NULL DEFAULT '',
  `company_email` text NOT NULL DEFAULT '',
  `industry` text NOT NULL DEFAULT '',
  `designation` text NOT NULL DEFAULT '',
  `website` text NOT NULL DEFAULT '',
  `location` text NOT NULL DEFAULT '',
  `about` text NOT NULL DEFAULT '',
  `company_size` text NOT NULL DEFAULT '',
  `phone` text NOT NULL DEFAULT '',
  `address` text NOT NULL DEFAULT '',
  `logo_file` text NOT NULL DEFAULT '',
  `verification_status` text NOT NULL DEFAULT 'pending',
  `verification_note` text NOT NULL DEFAULT '',
  `verified_at` text NOT NULL DEFAULT '',
  `company_public` int(11) NOT NULL DEFAULT 1,
  PRIMARY KEY (`user_id`),
  CONSTRAINT `recruiter_profiles_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `resource_tombstones` (
  `title` varchar(255) NOT NULL,
  `skill` varchar(255) NOT NULL,
  `url` varchar(255) NOT NULL,
  PRIMARY KEY (`title`,`skill`,`url`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `saved_jobs` (
  `user_id` int(11) NOT NULL,
  `job_id` int(11) NOT NULL,
  `saved_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  PRIMARY KEY (`user_id`,`job_id`),
  KEY `job_id` (`job_id`),
  CONSTRAINT `saved_jobs_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE,
  CONSTRAINT `saved_jobs_ibfk_2` FOREIGN KEY (`job_id`) REFERENCES `jobs` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `search_logs` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) DEFAULT NULL,
  `query` text NOT NULL DEFAULT '',
  `location` text NOT NULL DEFAULT '',
  `category` text NOT NULL DEFAULT '',
  `results` int(11) NOT NULL DEFAULT 0,
  `created_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  PRIMARY KEY (`id`),
  KEY `user_id` (`user_id`),
  KEY `idx_search_logs_time` (`created_at`(100)),
  CONSTRAINT `search_logs_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `skill_categories` (
  `skill` varchar(255) NOT NULL,
  `category` text NOT NULL,
  PRIMARY KEY (`skill`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `skill_gap_progress` (
  `user_id` int(11) NOT NULL,
  `job_id` int(11) NOT NULL,
  `skill` varchar(255) NOT NULL,
  `status` text NOT NULL DEFAULT 'Not Started',
  `updated_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  PRIMARY KEY (`user_id`,`job_id`,`skill`),
  KEY `job_id` (`job_id`),
  CONSTRAINT `skill_gap_progress_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE,
  CONSTRAINT `skill_gap_progress_ibfk_2` FOREIGN KEY (`job_id`) REFERENCES `jobs` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `user_resources` (
  `user_id` int(11) NOT NULL,
  `resource_id` int(11) NOT NULL,
  `is_saved` int(11) NOT NULL DEFAULT 0,
  `status` text NOT NULL DEFAULT 'Not Started',
  `completed_at` text NOT NULL DEFAULT '',
  `updated_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  PRIMARY KEY (`user_id`,`resource_id`),
  KEY `resource_id` (`resource_id`),
  CONSTRAINT `user_resources_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE,
  CONSTRAINT `user_resources_ibfk_2` FOREIGN KEY (`resource_id`) REFERENCES `learning_resources` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `user_skills` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` int(11) NOT NULL,
  `name` varchar(255) NOT NULL,
  `category` text NOT NULL,
  `proficiency` text NOT NULL DEFAULT 'Intermediate',
  `years` double DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `user_id` (`user_id`,`name`),
  KEY `idx_user_skills_user` (`user_id`),
  CONSTRAINT `user_skills_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=4 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE IF NOT EXISTS `users` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` text NOT NULL,
  `email` varchar(255) NOT NULL,
  `password_hash` text NOT NULL,
  `role` text NOT NULL CHECK (`role` in ('seeker','recruiter','admin')),
  `is_active` int(11) NOT NULL DEFAULT 1,
  `phone` text NOT NULL DEFAULT '',
  `seeker_type` text NOT NULL DEFAULT '',
  `session_version` int(11) NOT NULL DEFAULT 0,
  `created_at` text NOT NULL DEFAULT date_format(utc_timestamp(),'%Y-%m-%d %H:%i:%s'),
  `suspended_reason` text NOT NULL DEFAULT '',
  `suspended_at` text NOT NULL DEFAULT '',
  PRIMARY KEY (`id`),
  UNIQUE KEY `email` (`email`)
) ENGINE=InnoDB AUTO_INCREMENT=4 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40103 SET TIME_ZONE=@OLD_TIME_ZONE */;

/*!40101 SET SQL_MODE=@OLD_SQL_MODE */;
/*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;
/*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
/*!40111 SET SQL_NOTES=@OLD_SQL_NOTES */;

